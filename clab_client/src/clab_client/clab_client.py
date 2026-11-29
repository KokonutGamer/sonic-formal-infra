import requests
import yaml

from clab_client import LabQueryParameters
from pathlib import Path

SERVER = "localhost"
PORT = 8090
MAX_RETRIES = 10
RETRY_FACTOR = 1.25
INITIAL_RETRY = 1


class ClabClient:
    """
    Containerlab REST API client used to abstract HTTP request sending and
    response handling.

    Attributes
    ----------
    session : requests.Session
        TODO document
    """

    def __init__(
        self, username: str, password: str, session_duration: str = "24h"
    ):
        """
        Establishes an initial connection with the Containerlab API server.
        Saves the JWT sent from the server on successful login.

        Parameters
        ----------
        username : str
            The username of the user used for authentication
        password : str
            The password of the user used for authentication
        session_duration : str
            A duration string used to specify how long the JWT is valid
            (default is "24h")
        """

        if not username or not password:
            raise AssertionError  # username and password required

        self.username = username
        self.password = password
        self.session_duration = session_duration

    def __enter__(self):
        """
        Initializes the API client session with the server. The JWT returned
        from logging into the server is embedded in the authorization header
        for future requests in the client session.
        """
        self.session = requests.Session()
        self.session.verify = False

        res = self.session.post(
            f"http://{SERVER}:{PORT}/login",
            json={
                "password": self.password,
                "sessionDuration": self.session_duration,
                "username": self.username,
            },
            timeout=2,
        )

        # TODO check for token expiry

        if res.status_code != 200:
            raise AssertionError  # TODO error handling

        self.session.headers.update(
            {
                "Authorization": f"Bearer {res.json()['token']}",
                "Content-Type": "application/json",
            }
        )

        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """
        Ensures the Containerlab client's session is closed before deletion.
        """
        if self.session:
            self.session.close()

    @classmethod
    def from_creds(cls, creds: Path):
        raise NotImplementedError

    def list_labs(self) -> dict:
        res = self.session.get(f"http://{SERVER}:{PORT}/api/v1/labs")

        if res.status_code != 200:
            raise AssertionError  # TODO error handling

        return res.json()

    def apply_lab_on_disk(
        self, lab_name: str, query_params: LabQueryParameters
    ):
        """
        Path Parameters
        ---------------
        lab_name : str

        Query Parameters
        ---------------
        query_params : LabQueryParameters
        """

        res = self.session.post(
            f"http://{SERVER}:{PORT}/api/v1/labs/{lab_name}/apply",
            params=query_params.to_dict(),
        )

        if res.status_code != 200:
            raise AssertionError  # TODO error handling

        # TODO need to decide what the return type should look like
        # perhaps a dataclass
        return res.json()

    def deploy_lab(
        self, query_params: LabQueryParameters, topology_content: dict
    ):
        """
        Query Parameters
        ----------------
        query_params : LabQueryParameters
        """
        raise NotImplementedError

    def deploy_lab_from_file(
        self,
        topology_file: Path,
        query_params: LabQueryParameters | None = None,
    ):
        """
        Query Parameters
        ----------------
        query_params : LabQueryParameters
        """
        with open(topology_file, "r") as topo_yaml:
            topo_payload = yaml.safe_load(topo_yaml)

            res = self.session.post(
                f"http://{SERVER}:{PORT}/api/v1/labs",
                json={"topologyContent": topo_payload},
                params=query_params.to_dict() if query_params else None,
            )

            if res.status_code != 200:
                raise AssertionError  # TODO error handling

    def deploy_lab_on_disk(
        self, lab_name: str, query_params: LabQueryParameters
    ):
        """
        Path Parameters
        ---------------
        lab_name : str

        Query Parameters
        ----------------
        query_params : LabQueryParameters
        """
        res = self.session.post(
            f"http://{SERVER}:{PORT}/api/v1/labs/{lab_name}/deploy",
            params=query_params.to_dict(),
        )

        if res.status_code != 200:
            raise AssertionError  # TODO error handling

        # TODO JSON is a class with property fields; need to decide return type
        # perhaps a dataclass (same as redeploy_lab)
        return res.json()

    def inspect_lab(self, lab_name: str):
        """
        Path Parameters
        ---------------
        lab_name : str
        """
        res = self.session.get(f"http://{SERVER}:{PORT}/api/v1/labs/{lab_name}")

        if res.status_code != 200:
            raise AssertionError  # TODO error handling

        # TODO list of properties of each container in each lab
        # definitely turn into a list of dataclasses
        return res.json()

    def redeploy_lab(
        self, lab_name: str, query_params: LabQueryParameters | None = None
    ):
        """
        Path Parameters
        ---------------
        lab_name : str

        Query Parameters
        ----------------
        query_params : LabQueryParameters
        """

        res = self.session.put(f"http://{SERVER}:{PORT}/api/v1/labs/{lab_name}")

        if res.status_code != 200:
            raise AssertionError  # TODO error handling

        # TODO JSON is a class with property fields; need to decide return type
        # perhaps a dataclass (same as deploy_lab_on_disk)
        return res.json()

    def destroy_lab(
        self, lab_name: str, query_params: LabQueryParameters | None = None
    ):
        """
        Path Parameters
        ---------------
        lab_name : str

        Query Parameters
        ----------------
        query_params : LabQueryParameters
        """

        res = self.session.delete(
            f"http://{SERVER}:{PORT}/api/v1/labs/{lab_name}"
        )

        if res.status_code != 200:
            raise AssertionError  # TODO error handling

        # returns a string of the response
        return res.json()["message"]

    def exec_command(
        self,
        lab_name: str,
        command: str,
        query_params: LabQueryParameters | None = None,
    ):
        """
        Request Body
        ------------
        command : str

        Path Parameters
        ---------------
        lab_name : str

        Query Parameters
        ----------------
        query_params : LabQueryParameters
        """

        res = self.session.post(
            f"http://{SERVER}:{PORT}/api/v1/labs/{lab_name}/exec",
            params=query_params.to_dict() if query_params else None,
            json={"command": command},
        )

        if res.status_code != 200:
            raise AssertionError  # TODO error handling

        return res.json()
