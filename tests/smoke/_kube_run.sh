# shellcheck shell=bash
# smoke_kubectl_run: drop-in for `kubectl [-n NS] run NAME ... --rm -i ... -- CMD`
# that prints the pod's output exactly once and returns its exit code.
#
# kubectl >= 1.36 prints the output of a short-lived `run --rm -i` pod twice
# (the attach misses the finished container and falls back to its logs), and
# without --rm the output is sometimes lost. This helper never attaches: it
# creates the pod, waits until it has finished, prints `kubectl logs`, and
# deletes the pod.
smoke_kubectl_run() {
  local args=() ns_args=() name="" prev="" a
  for a in "$@"; do
    case "$a" in
      --rm|-i|--stdin|-it|--tty|-t|--attach|--quiet) ;;   # never attach
      *) args+=("$a") ;;
    esac
    if [[ "$prev" == "-n" || "$prev" == "--namespace" ]]; then ns_args=(-n "$a"); fi
    if [[ "$prev" == "run" && -z "$name" ]]; then name="$a"; fi
    prev="$a"
  done
  [[ -n "$name" ]] || { echo "smoke_kubectl_run: no pod name after 'run'" >&2; return 2; }
  kubectl "${args[@]}" >/dev/null || return 1
  local phase="" i
  for i in $(seq 1 300); do
    phase=$(kubectl "${ns_args[@]}" get pod "$name" -o jsonpath='{.status.phase}' 2>/dev/null || true)
    [[ "$phase" == "Succeeded" || "$phase" == "Failed" ]] && break
    sleep 1
  done
  # Read everything and delete the pod before printing: a caller piping into
  # `head` closes the pipe early, and SIGPIPE would skip the cleanup.
  local out rc
  out=$(kubectl "${ns_args[@]}" logs "$name" 2>/dev/null || true)
  rc=$(kubectl "${ns_args[@]}" get pod "$name" \
        -o jsonpath='{.status.containerStatuses[0].state.terminated.exitCode}' 2>/dev/null || true)
  kubectl "${ns_args[@]}" delete pod "$name" --wait=false >/dev/null 2>&1 || true
  printf '%s\n' "$out"
  [[ "$phase" == "Succeeded" || "$phase" == "Failed" ]] || return 124
  return "${rc:-1}"
}
