"""Print incoming VRChat OSC tracker packets on localhost."""
import argparse
from pythonosc import dispatcher
from pythonosc.osc_server import BlockingOSCUDPServer

p = argparse.ArgumentParser()
p.add_argument("--port", type=int, default=9000)
p.add_argument("--address", default="/tracking/trackers")
a = p.parse_args()
d = dispatcher.Dispatcher()
d.set_default_handler(lambda address, *values: print(f"{address:55} {[round(float(v), 4) for v in values]}"))
print(f"Listening on 127.0.0.1:{a.port}")
BlockingOSCUDPServer(("127.0.0.1", a.port), d).serve_forever()
