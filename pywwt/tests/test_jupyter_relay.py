from pathlib import Path
from textwrap import dedent

import pytest


def test_image_relay_while_cell_is_waiting():
    pytest.importorskip("ipykernel")
    from jupyter_client.manager import run_kernel

    image = Path(__file__).parent / "data" / "m101_swiftx.fits"
    with run_kernel() as client:
        cell = client.execute(dedent(f"""
            import asyncio
            from ipywidgets import Widget
            from pywwt import jupyter_relay
            from pywwt.jupyter import _maybe_perpetrate_mega_kernel_hack

            _maybe_perpetrate_mega_kernel_hack()
            jupyter_relay._server_base_url = "/"
            hub = jupyter_relay.get_relay_hub()
            ready = asyncio.Event()
            widget = Widget()
            widget.on_msg(lambda *_: ready.set())
            hub.serve_file({str(image)!r}, key="image")
            print(widget.model_id, flush=True)
            await asyncio.wait_for(ready.wait(), 15)
        """))

        # Act as the server extension fetching the image, then as the viewer
        # acknowledging receipt. Both messages must run before the cell exits.
        while True:
            msg = client.get_iopub_msg(timeout=30)
            if msg["parent_header"].get("msg_id") != cell:
                continue
            assert msg["msg_type"] != "error", msg["content"]
            if msg["msg_type"] == "stream" and msg["content"]["name"] == "stdout":
                widget_id = msg["content"]["text"].strip()
                break

        # An ordinary cell submitted in the meantime must remain queued.
        queued = client.execute("assert ready.is_set()")
        marker = {"_pywwtExpedite": True}
        request = client.session.msg("wwtkdr_resource_request", {
            "method": "GET", "key": "pywwt_image", "entry": image.name,
            "url": "/wwtkdr/pywwt_image/" + image.name, "data": {"content": marker},
        })
        client.shell_channel.send(request)
        reply = client.get_shell_msg(timeout=20)
        assert reply["msg_type"] == "wwtkdr_resource_reply", reply["content"]
        assert reply["parent_header"]["msg_id"] == request["header"]["msg_id"]
        assert reply["content"]["http_status"] == 200
        assert bytes(reply["buffers"][0]) == image.read_bytes()
        assert client.get_shell_msg(timeout=10)["content"]["more"] is False

        client.shell_channel.send(client.session.msg("comm_msg", {
            "comm_id": widget_id, "data": {"method": "custom", "content": marker},
        }))
        reply = client.get_shell_msg(timeout=20)
        assert reply["parent_header"]["msg_id"] == cell
        assert reply["content"]["status"] == "ok", reply["content"]
        reply = client.get_shell_msg(timeout=10)
        assert reply["parent_header"]["msg_id"] == queued
        assert reply["content"]["status"] == "ok", reply["content"]
