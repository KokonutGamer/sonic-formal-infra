"""Format script for CrossHair arg_dictionary test inputs.

Reads tests/linkstate_update_argdict.txt (or any arg_dictionary-format file from
`crosshair cover`), canonicalizes and dedupes inputs, re-executes the model on
each canonical input, and writes a JSON file of fully-populated test cases that
can compare against actual bgpd execution.

Run from anywhere:
    python3 path/to/format_tests.py [INPUT] [-o OUTPUT]
"""

import argparse
import copy
import json
import os
import textwrap
import yaml
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path


_HERE = (
    Path(__file__).resolve().parent
)  # <project-root>/models/bgp_ls/linkstate_mgmt/

_ROOT = _HERE.parent.parent.parent  # <project-root>/

_HOME = Path.home()

print(f"_ROOT: {_ROOT}")

from igp_primitives import sys_id_t, to_sys_id
from mbt.modeling_primitives import (
    # to_ipv4_opaque_address,  TODO make option
    # to_ipv4_opaque_prefix,   TODO make option
    opaque_addr_t,
    to_ipv6_opaque_address,
    to_ipv6_opaque_prefix,
)
from linkstate_data import (
    BApiLinkStateUpdate,
    LinkStateEvent,
    BgpLsLinkNlri,
    BgpLsPrefixNlri,
)
from api_bgp_ls_linkstate_update import (
    BgpLsLinkState,
    BgpAttributes,
)
from crosshair_target import (
    _correct_edge_params,
    _correct_subnet_params,
    _correct_ted_seed,
    _build_state_and_api,
)


DEFAULT_INPUT = _HERE / "tests" / "linkstate_update_argdict.txt"
DEFAULT_OUTPUT_DIR = _HERE / "tests"
DEFAULT_CLAB_DIR = _HOME / ".clab"
DEFAULT_ASN = 65001

"""Note that test cases are generated with an ASN; however, because CrossHair
finds no significant branches when different ASes interact with one another,
there isn't any useful scenario where more than one unique ASN is assigned.
Therefore, we define a default ASN for now; in the future, this script should
handle the generation of different ASes."""


@dataclass
class TestCase:
    """One row from a CrossHair arg_dictionary file, plus slots that the
    processing step fills in.

    After read_and_dedup_argdict, only test_id and inputs are populated.
    After format_test_case (which calls evaluate), all six are populated."""

    test_id: int  # sequential, starts at 1
    inputs: dict  # canonicalized kwargs
    initial_state: BgpLsLinkState | None = None
    api_param: BApiLinkStateUpdate | None = None
    final_state: BgpLsLinkState | None = None
    update_msg: BgpAttributes | None = None


def read_argdict(path: str) -> Iterator[TestCase]:
    """Stream TestCases from a CrossHair arg_dictionary output file.

    Each non-blank line is one Python expression (a dict of kwargs).
    Only the input side of TestCase is populated; computed fields stay None."""
    with open(path) as f:
        for line_no, line in enumerate(f, start=1):
            line = line.strip()
            if not line:
                continue
            # eval, not ast.literal_eval: CrossHair emits walrus aliases
            # (e.g., `v1:=(0, [])`) which ast rejects. Restricted __builtins__
            # keeps this safe for our trusted-but-walrus-containing input.
            inputs = eval(line, {"__builtins__": {}}, {})
            yield TestCase(test_id=line_no, inputs=inputs)


def canonicalize(inputs: dict) -> dict:
    """Run the same seed coercions the symbolic wrapper applies.

    After this pass, two raw inputs that map to the same model behavior
    become byte-identical, which lets us dedupe."""

    api_ls = inputs["api_ls"]
    match len(api_ls):
        case 4:
            api_ls = _correct_edge_params(*api_ls)
        case 2:
            api_ls = _correct_subnet_params(*api_ls)
        case _:
            raise ValueError(
                "Invalid number of parameters passed for api_ls - must be 2 "
                "(prefix) or 4 (link)"
            )

    link_seed, prefix_seed = _correct_ted_seed(
        inputs["link_seed"],
        inputs["prefix_seed"],
        api_ls if len(api_ls) == 4 else None,
        api_ls if len(api_ls) == 2 else None,
    )

    return {
        "link_seed": link_seed,
        "prefix_seed": prefix_seed,
        "api_event": inputs["api_event"],
        "api_asn": inputs["api_asn"],
        "api_level": inputs["api_level"],
        "api_ls": api_ls,
    }


def _hash_key(canonical: dict) -> tuple:
    """Hashable fingerprint of canonical inputs (lists become tuples)."""
    return (
        tuple(
            (src_sys_id, dest_sys_id, src, dest)
            for src_sys_id, dest_sys_id, src, dest in canonical["link_seed"]
        ),
        tuple(
            (adv_node, prefix) for adv_node, prefix in canonical["prefix_seed"]
        ),
        canonical["api_event"],
        canonical["api_asn"],
        canonical["api_level"],
        canonical["api_ls"],
    )


def read_and_dedup_argdict(path: str) -> Iterator[TestCase]:
    """Read, canonicalize, and dedupe.

    Yields the first occurrence of each canonical key, with `inputs` replaced
    by its canonical form. `test_id` is preserved from the source line so the
    survivor still points back to its original row in the input file."""
    seen: set[tuple] = set()
    for tc in read_argdict(path):
        canonical = canonicalize(tc.inputs)
        key = _hash_key(canonical)
        if key in seen:
            continue
        seen.add(key)
        yield TestCase(test_id=tc.test_id, inputs=canonical)


def evaluate(
    test_id: int,
    canonical: dict,
) -> tuple[
    BgpLsLinkState, BApiLinkStateUpdate, BgpLsLinkState, BgpAttributes | None
]:
    """Re-execute the model on canonical inputs.

    Returns (initial_state, api_param, final_state, downstream_msgs).
    `initial_state` is the freshly-built pre-state; `final_state` is a
    deep copy mutated by the transition.

    Asserts the invariant before and after — before is a sanity check on
    canonicalize() (its job is to produce invariant-satisfying states);
    after is the model's claimed property. Each test case is thus also
    an invariant check."""
    print(f"{canonical!r}")
    initial_state, api = _build_state_and_api(**canonical)
    assert initial_state.invariant(), (
        f"canonicalized inputs produced a non-invariant state: {canonical!r} "
        f"(ID: {test_id})"
    )
    final_state = copy.deepcopy(initial_state)
    res = final_state.api_bgp_ls_linkstate_update(api)
    assert final_state.invariant(), (
        f"transition broke invariant; inputs={canonical!r}, res={res!r} "
        f"(ID: {test_id})"
    )
    return initial_state, api, final_state, res


def format_json_test_case(tc: TestCase) -> dict:
    """Re-execute the model and produce the formatted output dict.

    Populates tc.initial_state / api_param / final_state / update_msg
    in place so in-memory consumers see a fully-formed TestCase."""
    initial_state, api, final_state, res = evaluate(tc.test_id, tc.inputs)
    tc.initial_state = initial_state
    tc.api_param = api
    tc.final_state = final_state
    tc.update_msg = res

    formatted = {
        "TestId": tc.test_id,
        "Op": f"api_bgp_ls_linkstate_{LinkStateEvent(api.event).name.lower()}",
        "InitialState": initial_state.to_dict(),
        "ApiParam": api.to_dict(),
        "FinalState": final_state.to_dict(),
    }

    if res and (msg_dict := res.to_dict()):
        formatted["UpdateMessage"] = msg_dict

    return formatted


def select_bgp_seeds(tc: TestCase) -> tuple[opaque_addr_t, opaque_addr_t]:
    """Selects the two next available IP seeds for the border router and the DUT
    router.

    Because Python uses dynamically-sized integers, there is no need to worry
    about limits. However, this can lead to degrading performance if enough IP
    address seeds are filled in; thankfully, most test cases generated by
    CrossHair should never reach a point where that many seeds are taken.
    """

    seen_ip = set()

    for _, _, local_ip, remote_ip in tc.inputs["link_seed"]:
        seen_ip.add(local_ip)
        seen_ip.add(remote_ip)

    if len(tc.inputs["api_ls"]) == 4:
        seen_ip.add(tc.inputs["api_ls"][2])  # local IP
        seen_ip.add(tc.inputs["api_ls"][3])  # remote IP

    border_seed = 1
    while border_seed in seen_ip:
        border_seed += 1

    dut_seed = border_seed + 1
    while dut_seed in seen_ip:
        dut_seed += 1

    return opaque_addr_t(border_seed), opaque_addr_t(dut_seed)


def write_dut_config_file(
    dut_ip: str,
    border_ip: str,
    topo_dir: Path,
    asn: int = DEFAULT_ASN,
    remote_asn: int = DEFAULT_ASN,
):
    """

    TODO for parameters, add IPv4Address option
    """

    preamble = textwrap.dedent("""\
        frr version 10.7.1
        frr defaults traditional
        !
        """)

    host = "hostname dut\n"

    bgp_config = textwrap.dedent(f"""\
        router bgp {asn}
         no bgp ebgp-requires-policy
         neighbor {border_ip} remote-as {remote_asn}
         address-family link-state
          neighbor {border_ip} activate
         exit-address-family
        !
        """)

    interfaces = textwrap.dedent(f"""\
        interface eth1
         ipv6 address {dut_ip}/64
        !
        """)

    with open(topo_dir / "dut.conf", "w") as f:
        f.write(preamble + host + bgp_config + interfaces)


def write_igp_config_file(
    node_id: int,
    node_sys_id: sys_id_t,
    adv_ip: list[str],
    topo_dir: Path,
    asn: int = DEFAULT_ASN,
    remote_asn: int = DEFAULT_ASN,
    dut_ip: str | None = None,
    border_ip: str | None = None,
):
    preamble = textwrap.dedent("""\
        frr version 10.7.1
        frr defaults traditional
        !
        """)

    host = f"hostname r{node_id}\n"

    # TODO add branch for IPv4
    isis_config = textwrap.dedent(f"""\
        router isis CORE
         net 49.0000.{to_sys_id(node_sys_id)}.00
         is-type level-2-only
         topology ipv6-unicast
         distribute link-state
        !
        """)

    interfaces = ""
    bgp_config = ""

    if border_ip and dut_ip:
        interfaces = textwrap.dedent(f"""\
            interface eth1
             ipv6 address {border_ip}/64
            !
            """)

        bgp_config = textwrap.dedent(f"""\
            router bgp {asn}
             no bgp ebgp-requires-policy
             neighbor {dut_ip} remote-as {remote_asn}
             neighbor {dut_ip} description SDN-Controller
             address-family link-state
              neighbor {dut_ip} activate
             exit-address-family
            !
            """)

    interfaces = interfaces + "".join(
        textwrap.dedent(f"""\
                interface eth{n}
                 ipv6 address {ip}
                 ipv6 router isis CORE
                 isis network point-to-point
                 no isis hello padding
                 link-params
                 exit-link-params
                !
                """)
        for n, ip in enumerate(adv_ip, start=2 if border_ip and dut_ip else 1)
    )

    with open(topo_dir / f"r{node_id}.conf", "w") as f:
        f.write(preamble + host + isis_config + interfaces + bgp_config)


def format_topo_test_case(tc: TestCase, topo_dir: Path) -> dict:
    """Re-execute the model and produce the Containerlab-compliant YAML.

    Populates tc.initial_state / api_param / final_state / update_msg in place
    so in-memory consumers see a fully-formed TestCase. As a side effect, config
    files will be generated to the topology directory."""

    # seeds selected are for the IP addresses used on the interfaces to connect
    # the device-under-test (DUT) with a router running IS-IS
    # border_seed, dut_seed = select_bgp_seeds(tc)

    initial_state, api, final_state, res = evaluate(tc.test_id, tc.inputs)
    tc.initial_state = initial_state
    tc.api_param = api
    tc.final_state = final_state
    tc.update_msg = res

    # build adjacency matrix of topology
    # ISO sys IDs define nodes; IP addresses define edges

    # build dict of node (ISO sys ID) -> interface (IP address)
    # assume no duplicate IP addresses exist
    node_ip = {}
    links = set()

    # TODO optimize if possible (duplicates should not affect logic but slower)
    for nlri in initial_state.rib + final_state.rib:
        match nlri:
            case BgpLsLinkNlri() as link_nlri:
                # TODO add branch for IPv4
                src_ip = (
                    f"{to_ipv6_opaque_address(link_nlri.link.interface)}/64"
                )
                dest_ip = (
                    f"{to_ipv6_opaque_address(link_nlri.link.neighbor)}/64"
                )

                node_ip.setdefault(link_nlri.source.igp_router_id, set()).add(
                    src_ip
                )

                node_ip.setdefault(
                    link_nlri.destination.igp_router_id, set()
                ).add(dest_ip)

                if (dest_ip, src_ip) not in links:
                    links.add((src_ip, dest_ip))

            case BgpLsPrefixNlri() as prefix_nlri:
                # TODO add branch for IPv4
                node_ip.setdefault(
                    prefix_nlri.local_node.igp_router_id, set()
                ).add(to_ipv6_opaque_prefix(prefix_nlri.prefix.prefix))

    topo_dir.mkdir(parents=True, exist_ok=True)

    ip_to_eth = {}
    yaml_nodes = {
        "dut": {"group": "brouters", "startup-config": "dut.conf"},
        "r0": {"group": "brouters", "startup-config": "r0.conf"},
    }

    for n, (sys_id, adv_ip) in enumerate(node_ip.items()):
        sorted_ip = sorted(adv_ip)

        if n == 0:
            # TODO change to programmatically picking
            dut_ip = "2001:db8:1::1"
            border_ip = "2001:db8:1::2"
            write_dut_config_file(dut_ip, border_ip, topo_dir)
            write_igp_config_file(
                n,
                sys_id,
                sorted_ip,
                topo_dir,
                dut_ip=dut_ip,
                border_ip=border_ip,
            )
        else:
            write_igp_config_file(n, sys_id, sorted_ip, topo_dir)

            yaml_nodes[f"r{n}"] = {
                "group": "irouters",
                "startup-config": f"r{n}.conf",
            }

        # track the physical link of each IP
        for eth_id, ip in enumerate(sorted_ip, start=2 if n == 0 else 1):
            ip_to_eth[ip] = f"r{n}:eth{eth_id}"

    # build YAML

    yaml_links = [{"endpoints": ["dut:eth1", "r0:eth1"]}]
    for src_ip, dest_ip in links:
        yaml_links.append(
            {"endpoints": [ip_to_eth[src_ip], ip_to_eth[dest_ip]]}
        )

    frr_image = "quay.io/frrouting/frr:containerlab-10.7.1"
    return {
        "name": f"topo{tc.test_id}",
        "topology": {
            "groups": {
                "brouters": {
                    "kind": "frr",
                    "image": frr_image,
                    "daemons": ["isisd", "bgpd"],
                },
                "irouters": {
                    "kind": "frr",
                    "image": frr_image,
                    "daemons": ["isisd"],
                },
            },
            "nodes": yaml_nodes,
            "links": yaml_links,
        },
    }


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Read a CrossHair arg_dictionary file, canonicalize + dedupe inputs"
            ", re-execute the model, and emit JSON test cases or Containerlab "
            "YAML topologies"
        ),
    )
    parser.add_argument(
        "input",
        nargs="?",
        default=DEFAULT_INPUT,
        help=f"Path to arg_dictionary file (default: {DEFAULT_INPUT})",
    )
    parser.add_argument(
        "--output-dir",
        default=DEFAULT_OUTPUT_DIR,
        help=f"Path to output directory (default: {DEFAULT_OUTPUT_DIR})",
    )
    parser.add_argument(
        "-t",
        "--topo",
        action="store_true",
        help="Output in Containerlab topology format instead of JSON.",
    )
    parser.add_argument(
        "--topo-dir",
        nargs="?",
        default=DEFAULT_CLAB_DIR,
        help=f"Path to Containerlab home directory (default: {DEFAULT_CLAB_DIR})",
    )
    parser.add_argument(
        "--address-type",  # TODO unused
        nargs="?",
        choices=["ipv4", "ipv6"],
        default="ipv4",
        help="Address type to use for output (choose from: ipv4, ipv6).",
    )
    args = parser.parse_args()

    raw = sum(1 for _ in read_argdict(args.input))
    cases = list(read_and_dedup_argdict(args.input))

    os.makedirs(args.output_dir, exist_ok=True)

    if args.topo:
        for tc in cases:
            topo_dir = args.topo_dir / f"topo{tc.test_id:03d}"
            topo = format_topo_test_case(tc, topo_dir)
            with open(
                topo_dir / f"topo{tc.test_id}.clab.yaml",
                "w",
                encoding="utf-8",
            ) as topo_file:
                yaml.safe_dump(
                    topo, topo_file, sort_keys=False, default_flow_style=False
                )
    else:
        # JSON output
        formatted = [format_json_test_case(tc) for tc in cases]
        with open(
            args.output_dir / "linkstate_update_formatted.json", "w"
        ) as topo_file:
            json.dump(formatted, topo_file, indent=2)

    print(f"path:     {args.input}")
    print(f"raw:      {raw} inputs")
    print(f"deduped:  {len(cases)} test cases")
    print(f"output:   {args.output_dir}")


if __name__ == "__main__":
    main()
