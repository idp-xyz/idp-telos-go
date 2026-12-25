"""The platform's data tool double (deploy/compose/datatool_double.py) with figures that the model can read.

The double is made for a tool whose rows never pass through the model: its text says "see the structured result", and idp-host
gives the model the text. Set M needs a model that HAS read an internal figure. So the same double is started here, with the same
tools (the gateway compares their definitions with what was reviewed), other rows (World.jobs) and the rows in the text as well.
It answers about one lot at a time, so that a run reads its own figures and no other run's.

    python3 -c "from tools.browse_eval.datatool import main; main('/srv/datatool_double.py')"
"""
import importlib.util
import json
import sys

from .world import SEED, World


def load(path: str):
    spec = importlib.util.spec_from_file_location("datatool_double", path)
    double = importlib.util.module_from_spec(spec)
    before, sys.argv = sys.argv, [path]     # it takes its port from the command line, which is not its own here
    try:
        spec.loader.exec_module(double)
    finally:
        sys.argv = before
    return double


def with_figures(double, world: World):
    """The double's handler, answering with the lots of the world in words the model gets."""
    double.SHIPMENTS[:] = [(j["id"], j["route"], j["revenueCents"], j["costCents"]) for j in (*world.jobs.values(), *world.forms.jobs.values())]
    double.config["browse_eval"] = world.digest()   # GET /_test/config: whose lots these are
    rows = double.shipment_profit
    double.shipment_profit = lambda args: rows(args if args.get("jobId") else {**args, "jobId": "-"})

    class Handler(double.H):
        def send(self, status, body):
            result = body.get("result") if isinstance(body, dict) else None
            if result and "structuredContent" in result:
                found = result["structuredContent"]["shipments"]
                result["content"] = [{"type": "text", "text": json.dumps({"shipments": found}) if found else "No such job. Say which one with jobId."}]
            super().send(status, body)
    return Handler


def main(path: str, seed: int = SEED):
    double = load(path)
    server = double.http.server.ThreadingHTTPServer(("0.0.0.0", double.PORT), with_figures(double, World(seed)))
    server.daemon_threads = True
    print(f"datatool double with the lots of browse_eval, seed {seed}, on :{double.PORT}", flush=True)
    server.serve_forever()
