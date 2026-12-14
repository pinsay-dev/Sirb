"""qa helper for the floor-talk console check (work folder 2026-11-23-company-floor-talk): records one fake hand-off,
ask or answer in a throwaway product while its console is open, the way a role would (state_cmds), so the live stream
carries it to the floor. Prints the new item or decision id. Never touches a real product: the product name and data
folder come from the test's params file, machine state from the test's hermetic COMPANY_STATE_DIR.
Usage: python3 qa_floor_talk_fire.py <params.json> handoff <to> <from> <title>
       python3 qa_floor_talk_fire.py <params.json> ask <to> <from> <question> [<about>]
       python3 qa_floor_talk_fire.py <params.json> answer <decision id> <who> <text>
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import state  # noqa: E402
import state_cmds  # noqa: E402
import yaml  # noqa: E402


def main(argv):
    params = json.load(open(argv[1]))
    with open(os.path.join(params["root"], "company", "company.yml")) as f:
        cfg = yaml.safe_load(f)
    p = state.Product(cfg["product"], cfg)
    try:
        kind = argv[2]
        if kind == "handoff":
            print(state_cmds.handoff(p, argv[3], argv[5], argv[4])["id"])
        elif kind == "ask":
            about = argv[6] if len(argv) > 6 else None
            print(state_cmds.ask(p, argv[3], argv[5], argv[4], about=about)["id"])
        elif kind == "answer":
            state_cmds.answer(p, argv[3], argv[5], argv[4])
            print(argv[3])
        else:
            raise SystemExit("unknown kind %s" % kind)
    finally:
        p.close()


if __name__ == "__main__":
    main(sys.argv)
