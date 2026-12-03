"""Shared loader for the per-rule test files: the guard module, a fake cwd and the read-only probe."""
import importlib.util
import os

SCRIPTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts")
WT = os.path.expanduser("~/projects/x")


def load_guard(path=os.path.join(SCRIPTS, "destructive-guard.py")):
    spec = importlib.util.spec_from_file_location("destructive_guard", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


G = load_guard()

# GUARD_MUTATE=<predicate> disables that rule's predicate for this run (tests/mutation_check.py sets it)
_mutate = os.environ.get("GUARD_MUTATE")
if _mutate:
    if _mutate not in G.PREDICATES:
        raise ValueError(f"GUARD_MUTATE={_mutate!r} is not one of {G.PREDICATES}")
    setattr(G, _mutate, lambda *a, **k: None)

# a read-only usage probe through `railway run` against production: allowed as written
SCRAPINGBEE = (
    "env -u RAILWAY_TOKEN railway run --service server --environment production -- bash -c "
    "'f=$(mktemp); curl -s -o \"$f\" -w \"usage http %{http_code}\\n\" "
    "\"https://app.scrapingbee.com/api/v1/usage?api_key=$SCRAPINGBEE_API_KEY\"; "
    "python3 -c \"import json,sys; print(json.load(open(sys.argv[1])))\" \"$f\"; rm -f \"$f\"'")
