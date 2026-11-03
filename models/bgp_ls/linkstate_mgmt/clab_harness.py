from argparse import ArgumentParser
from clab_client import ClabClient, ClabAPIServer, LabQueryParameters
from pathlib import Path
from dataclasses import dataclass
import json
import re
import time
from ipaddress import IPv4Address

_FILE_DIR = Path(__file__).resolve().parent
DEFAULT_TOPO_DIR = Path.home() / ".clab"
DEFAULT_LOG_DIR = _FILE_DIR / "logs"
DEFAULT_CREDS_FILE = _FILE_DIR / "creds.json"


@dataclass
class VtyshLinkState:
    vrf_id: int
    vrf_name: str
    table_version: int
    router_id: IPv4Address
    default_loc_prf: int
    local_as: int
    routes: dict
    total_routes: int
    total_paths: int
    num_routes: int


CAMEL_PATTERN = re.compile(r"([A-Z]+)([A-Z][a-z])")
CAMEL_START = re.compile(r"([a-z\d])([A-Z])")


def camel_to_snake(s: str) -> str:
    return CAMEL_START.sub(r"\1_\2", CAMEL_PATTERN.sub(r"\1_\2", s)).lower()


def poll_linkstate(
    client: ClabClient, lab_name: str, node: str
) -> VtyshLinkState:

    data = client.exec_command(
        lab_name,
        "vtysh -c 'show bgp link-state link-state json'",
        LabQueryParameters(node_filter=[node]),
    )

    ls_dict = json.loads(
        data[node][0]["stdout"],
        object_hook=lambda d: {camel_to_snake(k): v for k, v in d.items()},
    )

    return VtyshLinkState(**ls_dict)


def main() -> None:
    parser = ArgumentParser(
        prog="clab_harness",
        usage="",  # TODO
        description="Orchestrate BGP-LS topology test execution using "
        "Containerlab",
        epilog="",  # TODO
    )

    parser.add_argument(
        "-t",
        "--topo-dir",
        default=DEFAULT_TOPO_DIR,
        help=f"Path to topology directory (default: {DEFAULT_TOPO_DIR})",
    )

    parser.add_argument(
        "--log-dir",
        default=DEFAULT_LOG_DIR,
        help="Path to logs directory (default: "
        f"{DEFAULT_LOG_DIR.relative_to(_FILE_DIR)}",
    )

    parser.add_argument(
        "--keep-alive",
        default=True,
        help="Keep Containerlab API server running",
    )

    parser.add_argument(
        "--creds-file",
        default=DEFAULT_CREDS_FILE,
        help="Path to credentials file",
    )

    args = parser.parse_args()

    topo_dir = Path(args.topo_dir).resolve()

    log_dir = Path(args.log_dir).resolve()
    log_dir.mkdir(parents=False, exist_ok=True)

    with open(args.creds_file, "r") as c:
        creds = json.load(c)

    with (
        ClabAPIServer(_FILE_DIR / "logs", keep_alive=args.keep_alive) as _,
        ClabClient(creds["username"], creds["password"]) as client,
    ):
        init_topo = topo_dir / "initial_topology" / "topo1" / "topo1.clab.yaml"

        if not init_topo.exists():
            raise AssertionError  # TODO error handling

        deploy_json = client.deploy_lab_on_disk(
            "topo1",
            LabQueryParameters(
                path=str(init_topo.relative_to(topo_dir)), reconfigure=True
            ),
        )

        for node in deploy_json["topo1"]:
            print(f"Node {node['name']} deployed ({node['ipv4_address']} IPv4)")

        time.sleep(5)

        linkstate = poll_linkstate(client, "topo1", "clab-topo1-dut")
        for src, dest in linkstate.routes.items():
            print(src)
            print(json.dumps(dest, indent=4, sort_keys=True))

        final_topo = topo_dir / "final_topology" / "topo1" / "topo1.clab.yaml"

        if not final_topo.exists():
            raise AssertionError  # TODO error handling

        apply_json = client.apply_lab_on_disk(
            "topo1",
            LabQueryParameters(path=str(final_topo.relative_to(topo_dir))),
        )

        print("Newly added links:")

        for link in apply_json["addedLinks"]:
            print(link)

        time.sleep(30)

        linkstate = poll_linkstate(client, "topo1", "clab-topo1-dut")
        for src, dest in linkstate.routes.items():
            print(src)
            print(json.dumps(dest, indent=4, sort_keys=True))

        message = client.destroy_lab("topo1")
        print(message)

        time.sleep(5)


if __name__ == "__main__":
    main()
