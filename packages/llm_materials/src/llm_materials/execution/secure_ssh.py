"""Verified SSH transport for DPDispatcher; serialized state contains references only."""

import json
import os
import re
from contextlib import suppress
from pathlib import Path

import paramiko
from dargs import Argument
from dpdispatcher.contexts.ssh_context import SSHContext, SSHSession


class SSHConfigurationError(RuntimeError):
    """Safe, credential-free connection diagnostic."""


def _credentials(reference: str) -> dict[str, str]:
    # Resolve on every connection/reconnection, never into the serializable profile.
    if not isinstance(reference, str) or not re.fullmatch(
        r"env://[A-Za-z_][A-Za-z0-9_]*", reference
    ):
        raise SSHConfigurationError("SSH requires env://NAME; secret:// has no configured provider")
    raw = os.environ.get(reference[6:])
    if raw is None:
        raise SSHConfigurationError("SSH credential environment variable is not set")
    try:
        value = json.loads(raw)
    except (ValueError, TypeError):
        raise SSHConfigurationError("SSH credential variable must contain a JSON object") from None
    if not isinstance(value, dict) or any(
        key not in {"key_filename", "password", "passphrase"}
        or not isinstance(item, str)
        or not item
        for key, item in value.items()
    ):
        raise SSHConfigurationError(
            "SSH credential fields must be nonempty strings: key_filename, password, passphrase"
        )
    return value


class SecureSSHSession(SSHSession):
    """Reuse transfer operations, replacing all connection and reconnect setup."""

    def __init__(
        self,
        *,
        hostname,
        username,
        credential_ref,
        port=22,
        known_hosts=None,
        key_filename=None,
        timeout=10,
        tar_compress=True,
        look_for_keys=True,
        allow_agent=True,
        **unsupported,
    ):
        if unsupported:
            raise SSHConfigurationError(
                "Unsupported SSH option; proxy commands, execute_command "
                "and TOTP are not configured"
            )
        self.hostname = hostname
        self.username = username
        self.port = port
        self.credential_ref = credential_ref
        self.known_hosts = str(
            Path(known_hosts).expanduser() if known_hosts else Path.home() / ".ssh" / "known_hosts"
        )
        self.key_filename = key_filename
        self.timeout = timeout
        self.tar_compress = tar_compress
        self.look_for_keys = look_for_keys
        self.allow_agent = allow_agent
        self.ssh = None
        self._sftp = None
        self._setup_ssh()

    def _setup_ssh(self):
        auth = _credentials(self.credential_ref)
        if self.key_filename is not None:
            if "key_filename" in auth and auth["key_filename"] != self.key_filename:
                raise SSHConfigurationError("SSH key file settings disagree")
            auth["key_filename"] = self.key_filename
        client = paramiko.SSHClient()
        try:
            client.load_host_keys(self.known_hosts)
            client.set_missing_host_key_policy(paramiko.RejectPolicy())
            client.connect(
                hostname=self.hostname,
                port=self.port,
                username=self.username,
                timeout=self.timeout,
                banner_timeout=self.timeout,
                auth_timeout=self.timeout,
                allow_agent=self.allow_agent,
                look_for_keys=self.look_for_keys,
                compress=True,
                **auth,
            )
            client.get_transport().set_keepalive(60)
        except Exception:
            client.close()
            # Library exceptions may contain credentials or local paths. Do not chain them.
            raise SSHConfigurationError(
                "SSH connection refused or failed: check trusted known_hosts, "
                "authentication and connectivity locally"
            ) from None
        finally:
            auth.clear()
        if self.ssh is not None:
            self.ssh.close()
        self.ssh = client
        self._sftp = None

    def ensure_alive(self, *args, **kwargs):
        # No automatic retry loop on host-key or authentication failures.
        if not self._check_alive():
            self._setup_ssh()


class SecureSSHContext(SSHContext):
    """DPDispatcher context with reference-only serialization and verified sessions."""

    alias = ()

    def __init__(
        self, local_root, remote_root, remote_profile, clean_asynchronously=False, **kwargs
    ):
        # SSHContext.__init__ hardcodes the unsafe upstream session. Keep only its
        # initialization contract here; transfer/scheduler operations remain upstream.
        self.init_local_root = local_root
        self.init_remote_root = remote_root
        self.temp_local_root = os.path.abspath(local_root)
        self.temp_remote_root = remote_root
        self.remote_root = None
        self.remote_profile = dict(remote_profile)
        self.clean_asynchronously = clean_asynchronously
        self.ssh_session = SecureSSHSession(**remote_profile)
        self.ssh_session.ensure_alive()
        with suppress(OSError):
            self.sftp.mkdir(self.temp_remote_root)

    @classmethod
    def machine_subfields(cls):
        # Session validates options; no defaults or secret values enter serialization.
        return [Argument("remote_profile", dict)]
