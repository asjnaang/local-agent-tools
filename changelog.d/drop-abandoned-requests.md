- **A request whose client has left no longer holds up the next one.** The port of the local model server
  (`scripts/local-sidekick.sh`) hands an OptiQ server one request at a time and drops a waiting one when its client has gone.
  `SIDEKICK_AT_ONCE=N` changes how many go at once; 0 is no limit. Run `scripts/local-sidekick.sh start` once to use it.
