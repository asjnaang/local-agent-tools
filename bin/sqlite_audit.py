"""Read-only SQLite storage accounting without exposing row contents."""
import argparse
import json
from pathlib import Path
import sqlite3


def audit(path, limit=20):
    path = Path(path).resolve(strict=True)
    if not 1 <= limit <= 100:
        raise ValueError('limit must be between 1 and 100')
    connection = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)
    try:
        connection.execute('PRAGMA query_only=ON')
        connection.execute('BEGIN')
        result = {'path': str(path), 'file_bytes': path.stat().st_size,
                  'page_size': connection.execute('PRAGMA page_size').fetchone()[0],
                  'pages': connection.execute('PRAGMA page_count').fetchone()[0],
                  'free_pages': connection.execute('PRAGMA freelist_count').fetchone()[0],
                  'warnings': []}
        try:
            rows = connection.execute('SELECT name,SUM(pgsize),SUM(payload),SUM(unused) FROM dbstat '
                                      'GROUP BY name ORDER BY SUM(pgsize) DESC,name').fetchall()
            result['objects'] = [dict(zip(('name', 'page_bytes', 'payload_bytes', 'unused_bytes'), row))
                                 for row in rows[:limit]]
            result['omitted_objects'] = max(0, len(rows) - limit)
        except sqlite3.OperationalError as error:
            if 'no such table: dbstat' not in str(error):
                raise
            result['warnings'].append('This Python SQLite build lacks dbstat; per-object accounting unavailable.')
        if Path(str(path) + '-wal').exists():
            result['warnings'].append('WAL exists: file_bytes alone excludes committed WAL pages; page counts use a read transaction.')
        return result
    finally:
        connection.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('database', type=Path)
    parser.add_argument('--limit', type=int, default=20)
    args = parser.parse_args()
    try:
        print(json.dumps(audit(args.database, args.limit), indent=2))
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(1, f'SQLite audit failed: {error}\n')


if __name__ == '__main__':
    main()
