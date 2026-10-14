"""No network: exercise the actual Paramiko handshake with a fake transport."""

import json
from unittest.mock import Mock

import paramiko
import pytest
from llm_materials.execution.secure_ssh import (
    SecureSSHContext,
    SecureSSHSession,
    SSHConfigurationError,
)


def test_reference_resolved_only_at_connect_and_not_serialized(monkeypatch, tmp_path):
    monkeypatch.setenv("TEST_LLM_MC_AUTH", json.dumps({"password": "synthetic-canary"}))
    client = Mock()
    monkeypatch.setattr(paramiko, "SSHClient", lambda: client)
    session = SecureSSHSession(
        hostname="example.invalid",
        username="researcher",
        credential_ref="env://TEST_LLM_MC_AUTH",
        known_hosts=str(tmp_path / "known_hosts"),
    )
    assert isinstance(client.set_missing_host_key_policy.call_args.args[0], paramiko.RejectPolicy)
    assert client.connect.call_args.kwargs["password"] == "synthetic-canary"
    assert "synthetic-canary" not in repr(vars(session))
    monkeypatch.setenv("TEST_LLM_MC_AUTH", json.dumps({"password": "rotated-canary"}))
    session._setup_ssh()
    assert client.connect.call_args.kwargs["password"] == "rotated-canary"


@pytest.mark.parametrize(
    "value", ["not-json", '{"hostname":"attacker.invalid"}', '{"password":123}']
)
def test_bad_reference_stops_before_connect(monkeypatch, value):
    monkeypatch.setenv("TEST_LLM_MC_AUTH", value)
    client = Mock()
    monkeypatch.setattr(paramiko, "SSHClient", lambda: client)
    with pytest.raises(SSHConfigurationError) as error:
        SecureSSHSession(
            hostname="example.invalid",
            username="researcher",
            credential_ref="env://TEST_LLM_MC_AUTH",
        )
    assert value not in str(error.value)
    client.connect.assert_not_called()


def test_auth_failure_is_redacted_and_client_closed(monkeypatch):
    monkeypatch.setenv("TEST_LLM_MC_AUTH", '{"password":"synthetic-canary"}')
    client = Mock()
    client.connect.side_effect = paramiko.AuthenticationException("synthetic-canary")
    monkeypatch.setattr(paramiko, "SSHClient", lambda: client)
    with pytest.raises(SSHConfigurationError) as error:
        SecureSSHSession(
            hostname="example.invalid",
            username="researcher",
            credential_ref="env://TEST_LLM_MC_AUTH",
        )
    assert "synthetic-canary" not in str(error.value)
    client.close.assert_called_once()


@pytest.mark.parametrize("trusted", ["match", "unknown", "changed"])
def test_actual_paramiko_rejects_untrusted_peer_before_auth(monkeypatch, tmp_path, trusted):
    # Exercise SSHClient.connect itself, replacing only sockets/transport and authentication.
    from llm_materials.execution import secure_ssh

    peer = paramiko.RSAKey.generate(1024)
    other = paramiko.RSAKey.generate(1024)
    keys = paramiko.HostKeys()
    if trusted != "unknown":
        keys.add("[example.invalid]:2222", "ssh-rsa", peer if trusted == "match" else other)
    known = tmp_path / "known_hosts"
    keys.save(str(known))
    client = paramiko.SSHClient()
    transport = Mock()
    transport.get_remote_server_key.return_value = peer
    transport.get_security_options.return_value.key_types = ("rsa-sha2-512", "ssh-rsa")
    monkeypatch.setattr(paramiko, "Transport", lambda *a, **kw: transport)
    monkeypatch.setattr(paramiko.client, "Transport", lambda *a, **kw: transport)
    monkeypatch.setattr(
        paramiko.client.socket, "getaddrinfo", lambda *a: [(2, 1, 6, "", ("127.0.0.1", 2222))]
    )
    monkeypatch.setattr(paramiko.client.socket, "socket", lambda *a: Mock())
    auth = Mock()
    monkeypatch.setattr(client, "_auth", auth)
    monkeypatch.setattr(secure_ssh.paramiko, "SSHClient", lambda: client)
    monkeypatch.setenv("TEST_LLM_MC_AUTH", "{}")
    kwargs = dict(
        hostname="example.invalid",
        username="researcher",
        port=2222,
        known_hosts=str(known),
        credential_ref="env://TEST_LLM_MC_AUTH",
    )
    if trusted == "match":
        SecureSSHSession(**kwargs)
        auth.assert_called_once()
    else:
        with pytest.raises(SSHConfigurationError):
            SecureSSHSession(**kwargs)
        auth.assert_not_called()


def test_context_serializes_reference_only(monkeypatch, tmp_path):
    from dpdispatcher import Machine
    from llm_materials.execution import secure_ssh

    monkeypatch.setattr(secure_ssh, "SecureSSHSession", Mock())
    remote = {
        "hostname": "example.invalid",
        "username": "researcher",
        "credential_ref": "env://TEST_LLM_MC_AUTH",
    }
    machine = Machine.load_from_dict(
        dict(
            batch_type="Slurm",
            context_type="SecureSSHContext",
            local_root=str(tmp_path),
            remote_root="/work/research",
            remote_profile=remote,
            retry_count=0,
        )
    )
    serialized = machine.serialize()
    assert serialized["remote_profile"] == remote
    assert isinstance(machine.context, SecureSSHContext)
    restored = Machine.deserialize(serialized)
    assert isinstance(restored.context, SecureSSHContext)


@pytest.mark.parametrize("reference", ["secret://site", "env://UNSET_SYNTHETIC_SSH"])
def test_unavailable_reference_has_no_network_fallback(monkeypatch, reference):
    monkeypatch.delenv("UNSET_SYNTHETIC_SSH", raising=False)
    client = Mock()
    monkeypatch.setattr(paramiko, "SSHClient", lambda: client)
    with pytest.raises(SSHConfigurationError):
        SecureSSHSession(
            hostname="example.invalid", username="researcher", credential_ref=reference
        )
    client.connect.assert_not_called()
