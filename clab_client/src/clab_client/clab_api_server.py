from datetime import datetime, UTC
from pathlib import Path
import requests
import json
import shutil
import subprocess
import time

SERVER = "localhost"
PORT = 8090
COMMAND_NAME = "containerlab"
DEFAULT_ARG_LIST = [COMMAND_NAME, "tools", "api-server"]

# Process retry config
PROC_MAX_RETRIES = 3
PROC_RETRY_FACTOR = 1.5
PROC_INITIAL_RETRY = 1  # in seconds

# API retry config
API_MAX_RETRIES = 10
API_RETRY_FACTOR = 2
API_INITIAL_RETRY = 3


class ClabAPIServer:
    def __init__(self, log_dir: Path, keep_alive: bool = True):
        self.log_dir = log_dir
        self.timestamp = datetime.now(UTC).strftime("%Y-%m-%d-%H-%M-%S")
        self.log_file_name = f"clab-api-server_{self.timestamp}.log"
        self.keep_alive = keep_alive

        if (
            not self._check_containerlab_installed()
            or not self._check_docker_installed()
        ):
            raise NotImplementedError  # TODO error handling

    def __enter__(self):
        """
        Context manager paradigm for initializing the API server.
        """
        self.log_file_ostream = open(self.log_dir / self.log_file_name, "wb")

        if not self._check_server_already_running():
            self._start_api_server()

        # exponential backoff
        for exp in range(PROC_MAX_RETRIES):
            if self._check_server_already_running():
                break

            time.sleep(PROC_INITIAL_RETRY * PROC_RETRY_FACTOR**exp)

        self._probe_server_port()
        print("Server ready.")
        time.sleep(3)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """
        Context manager paradigm for terminating the API server.
        """
        if not self.keep_alive and self._check_server_already_running():
            self._stop_api_server()

        if self.log_file_ostream and not self.log_file_ostream.closed:
            self.log_file_ostream.close()

    def _check_containerlab_installed(self) -> bool:
        """
        Checks if Containerlab is installed on the host machine.
        """

        return shutil.which(COMMAND_NAME) is not None

    def _check_server_already_running(self) -> bool:
        """
        Checks if the API server is already running.
        """

        res = subprocess.run(
            DEFAULT_ARG_LIST + ["status", "-f", "json"],
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )

        if res.stdout:
            status = json.loads(res.stdout)
            return bool(status)

        return False

    def _check_docker_installed(self) -> bool:
        """
        Checks if Docker is installed on the host machine.
        """
        return shutil.which("docker") is not None

    def _start_api_server(self) -> None:
        """
        Initializes the Containerlab API server.
        """
        res = subprocess.run(
            DEFAULT_ARG_LIST + ["start", "--tls-enable=false"],
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )

        if res.stdout:
            self.log_file_ostream.write(res.stdout)

    def _probe_server_port(self) -> None:
        print("Probing server health...")
        for exp in range(API_MAX_RETRIES):
            if self._check_server_port_active():
                return

            print(f"Retrying... ({exp + 1} retr{'y' if exp == 0 else 'ies'})")
            time.sleep(API_INITIAL_RETRY * API_RETRY_FACTOR**exp)

        raise RuntimeError(
            f"Containerlab API server not available after {API_MAX_RETRIES} "
            f"retr{'y' if API_MAX_RETRIES == 1 else 'ies'}"
        )

    def _check_server_port_active(self) -> bool:
        try:
            res = requests.get(f"http://{SERVER}:{PORT}/health")
            return res.status_code == 200
        except requests.ConnectionError:
            return False

    def _stop_api_server(self) -> None:
        """
        Terminates the Containerlab API server.
        """
        res = subprocess.run(
            DEFAULT_ARG_LIST + ["stop"],
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )

        if res.stdout:
            self.log_file_ostream.write(res.stdout)
