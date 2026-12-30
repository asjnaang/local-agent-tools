# when.py: the next times of a schedule

`next_times(rule, after, count, closed=())` returns a list of at most `count` strings `YYYY-MM-DD HH:MM`, in order, each strictly later than
`after` (same form). `closed` holds dates `YYYY-MM-DD`. Standard library only.

A rule is five fields, `MINUTE HOUR DAY MONTH WEEKDAY`, separated by any white space, then any number of clauses, each after a `;`.

## Fields
1. A field is `*` or a comma-separated list. A part is a number, a range `a-b`, or `*` or a range followed by a step: `*/15`, `8-18/2`. A step counts from the start of its range.
2. A range whose start is above its end wraps around: hour `22-2` is 22, 23, 0, 1, 2. A step goes on across the wrap: `22-4/3` is 22, 1, 4.
3. MONTH also takes `jan` to `dec`, WEEKDAY `mon` to `sun`, in any case, in ranges too. WEEKDAY 1 is Monday and 7 is Sunday. There is no 0.
4. DAY also takes `L` (the last day of the month), `L-n` (n days before the last day) and `nW`: the working day nearest to day n, in the same month. A working day is Monday to Friday and not closed. When two are equally near, the earlier one counts. A month without a day n has no `nW`.
5. WEEKDAY also takes `fri#2` (the second Friday of the month) and `fri#L` (the last one).
6. When DAY and WEEKDAY are both not `*`, a day must match both.

## Clauses
Spaces around `;` and `=` do not matter. Clause names are in lower case. A clause given twice is an error.
7. `from=DATE` and `until=DATE`: only days from the first and up to the second, both included.
8. `every=Nw`: only weeks whose distance from the week of `from` is a multiple of N, a number from 1. Weeks start on Monday. Without `from` it is an error.
9. `closed=skip` (also when the clause is missing): no run on a closed day. `closed=run`: closed days do not matter for this rule 9. `closed=next`: a run on a closed day moves to the next day that is not closed, at the same time of day; Saturday and Sunday are fine. Rules 4, 7 and 8 look at the day before it is moved.
10. Two runs at the same minute count once. A run that moves from before `after` to later than `after` counts.
11. Days later than 1830 days after the day of `after` are not looked at, so the list can be shorter than `count`.

## Errors
12. A wrong field raises `ValueError('bad minute: TEXT')`, with `minute`, `hour`, `day`, `month` or `weekday` and the whole field as it was written. This includes numbers out of range, a step of 0 and empty parts. The first wrong field from the left is named.
13. Any wrong clause raises `ValueError('bad clause: TEXT')` with the clause without the spaces around it. Another number of fields raises `ValueError('bad rule: TEXT')` with the part before the first `;`, without the spaces around it. Fields are checked before clauses.
