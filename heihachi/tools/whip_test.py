"""DEV: make player 1 whip N times through the Overlunky bridge (stolen input, no focus needed).

  python heihachi/tools/whip_test.py [count]

Needs the bridge running and Overlunky's disable_pause option on (set here) so the unfocused game keeps running.
"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "dev"))
from bridge import lua  # noqa: E402

n = int(sys.argv[1]) if len(sys.argv) > 1 else 1
start = time.time()
print(lua("get_bucket().overlunky.set_options.disable_pause = true; game_manager.pause_ui.visibility = 0; "
          "state.pause = 0; god(true); local u = players[1].uid; steal_input(u); send_input(u, INPUTS.NONE); "
          "return players[1].type.id == ENT_TYPE.CHAR_AU"), flush=True)
try:
    for i in range(n):
        time.sleep(0.1)
        lua("send_input(players[1].uid, INPUTS.WHIP)")
        time.sleep(0.45)
        lua("send_input(players[1].uid, INPUTS.NONE)")
        print(f"whip {i + 1}/{n} {time.time() - start:.1f}s", flush=True)
finally:
    print(lua("return_input(players[1].uid); return 'returned', state.time_level"), flush=True)
