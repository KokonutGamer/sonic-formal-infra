from dataclasses import dataclass, asdict
from ipaddress import IPv4Network, IPv6Network


@dataclass
class LabQueryParameters:
    """
    General-purpose lab query parameters for API calls. Note that not all
    parameters are required or taken by each API call.

    API methods using this include:
    - Apply on-disk topology
    - Deploy on-disk topology
    - Deploy lab
    - Deploy lab from archive
    - Redeploy lab
    - Destroy lab
    """

    cleanup: bool | None = None
    dry_run: bool | None = None
    export_template: str | None = None
    graceful: bool | None = None
    gracefulTimeout: str | None = None
    includeLogs: bool | None = None
    ipv4_subnet: IPv4Network | None = None
    ipv6_subnet: IPv6Network | None = None
    keepMgmtNet: bool | None = None
    lab_name_override: str | None = None
    max_workers: int | None = None
    network: str | None = None
    node_filter: list[str] | None = None
    path: str | None = None
    purge_lab_dir: bool | None = None
    reconfigure: bool | None = None
    skip_labdir_acl: bool | None = None
    skip_post_deploy: bool | None = None
    stream: bool | None = None
    vars_path: str | None = None

    def to_dict(self):
        return {
            snake_to_camel(k): val_to_str(v)
            for k, v in asdict(self).items()
            if v is not None
        }


def val_to_str(val) -> str:
    match val:
        case bool():
            return str(val).lower()
        case list():
            return ", ".join(val)
        case _:
            return str(val)


def snake_to_camel(s: str) -> str:
    first, *rest = s.split("_")
    return first + "".join(x.capitalize() for x in rest)
