from runs.diagnose import hint_for


def test_hints_for_windows_and_limit():
    assert "Limit" in hint_for("Specified inventory, host pattern and/or --limit leaves us with no hosts to target.")
    # An unreachable server takes precedence over the port
    assert hint_for("HTTPSConnectionPool(host='a', port=5986): [Errno 113] No route to host").startswith("No route")
    assert "5985" in hint_for("HTTPSConnectionPool(host='a', port=5986): Connection refused")
    assert "password" in hint_for("ntlm: the specified credentials were rejected by the server")
