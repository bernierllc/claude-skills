"""Shared loader for the per-rule test files: the guard module, a fake cwd and the read-only probe."""
import importlib.util
import os
import shlex

SCRIPTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts")
WT = os.path.expanduser("~/projects/x")

# GUARD_MUTATE=<predicate> breaks that predicate in every guard this run loads (tests/mutation_check.py sets it)
_mutate = os.environ.get("GUARD_MUTATE")


def mutant(mod):
    """What replaces the predicate: a function that returns None, or for is_allowed_form, which allows instead of
    blocking, one that allows a configured command with anything behind it."""
    if _mutate not in mod.PREDICATES:
        raise ValueError(f"GUARD_MUTATE={_mutate!r} is not one of {mod.PREDICATES}")
    if _mutate == "is_allowed_form":
        return lambda cmd: any(shlex.split(cmd)[:len(a)] == a for a in mod.allowed_forms())
    return lambda *a, **k: None


def load_guard(path=os.path.join(SCRIPTS, "destructive-guard.py")):
    spec = importlib.util.spec_from_file_location("destructive_guard", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if _mutate:
        setattr(mod, _mutate, mutant(mod))
    return mod


G = load_guard()

# a read-only usage probe through `railway run` against production: allowed as written
SCRAPINGBEE = (
    "env -u RAILWAY_TOKEN railway run --service server --environment production -- bash -c "
    "'f=$(mktemp); curl -s -o \"$f\" -w \"usage http %{http_code}\\n\" "
    "\"https://app.scrapingbee.com/api/v1/usage?api_key=$SCRAPINGBEE_API_KEY\"; "
    "jq . \"$f\"; rm -f \"$f\"'")
