#!/usr/bin/env python3
"""Replay one original message using only its consumer context's credential."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from broker_tls import broker_ca_file
from dev import ROOT, load
from secret_files import broker_url

parser = argparse.ArgumentParser(description=__doc__)
catalogue = json.loads((ROOT / "services/storefront/apps/replay/generated.json").read_text())
consumers = {entry["consumer"]: entry["consumer"] for entry in catalogue}
consumers.update(
    {
        entry["consumer"] + ".command": entry["consumer"] + ".command"
        for entry in catalogue
        if entry["command"]
    }
)
parser.add_argument("consumer", choices=consumers)
parser.add_argument("--env-file", type=Path, default=ROOT / ".local/dev.env")
args = parser.parse_args()
consumer = consumers[args.consumer]
owner = consumer.split(".", 1)[0]
values = load(args.env_file)
ca_file = broker_ca_file(args.env_file)
broker = broker_url(
    f"cafe_{owner}", values[owner.upper() + "_BROKER_PASSWORD"], "127.0.0.1", values["AMQP_PORT"], ca_file
)
environment = dict(os.environ, APP_ENV="development", BROKER_URL=broker, BROKER_TLS_CA_FILE=str(ca_file))
subprocess.run(
    [sys.executable, "scripts/go.py", "run", "./apps/replay", consumer],
    cwd=ROOT,
    env=environment,
    check=True,
)
