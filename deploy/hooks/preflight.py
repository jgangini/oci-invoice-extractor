"""Validate release inputs from the pinned Deploy Studio source before provisioning."""

import base64
import ipaddress
import json
import os
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[2]
SQL_FILES = ("schema", "api", "uploads", "query_agent", "grants", "seed")


GROK_DIRECT_REGIONS = {"us-ashburn-1", "us-chicago-1", "us-phoenix-1"}


class InputError(ValueError):
    """An actionable message safe to include in the Studio event log."""


def validate_query_profile(inputs, region):
    mode = inputs.get("query_agent_profile", "skip")
    if mode not in {"skip", "prepare"}:
        raise InputError("Choose a supported Select AI profile mode.")
    if mode == "prepare" and region not in GROK_DIRECT_REGIONS:
        raise InputError("Preparing Grok 4.7 requires Ashburn, Chicago, or Phoenix.")
    return mode == "prepare"


def context_file(variable):
    return json.loads(Path(os.environ[variable]).read_text(encoding="utf-8"))


def config_for(region):
    import oci

    config = oci.config.from_file(os.environ["DEPLOY_STUDIO_OCI_CONFIG"])
    config.update(region=region, key_file=os.environ["DEPLOY_STUDIO_OCI_KEY"])
    return config


def read_password(client, secret_id):
    bundle = client.get_secret_bundle(secret_id, stage="CURRENT").data
    return base64.b64decode(bundle.secret_bundle_content.content, validate=True).decode("utf-8")


def password_valid(password, username):
    return (12 <= len(password) <= 30 and password.isascii() and password.isprintable()
            and '"' not in password and username.casefold() not in password.casefold()
            and all(re.search(pattern, password) for pattern in ("[a-z]", "[A-Z]", "[0-9]")))


def check_cidrs(value):
    if value.strip() == "0.0.0.0/0":
        return
    items = [item.strip() for item in value.split(",")]
    if any(not re.fullmatch(r"[0-9.]+/(?:2[4-9]|3[0-2])", item) for item in items):
        raise InputError("Use 0.0.0.0/0 by itself or enter public IPv4 CIDRs /24 to /32 separated by commas.")
    try:
        networks = [ipaddress.IPv4Network(item) for item in items]
    except ValueError:
        raise InputError("Enter public IPv4 ranges, for example an address followed by /32.") from None
    if any(not net.is_global for net in networks):
        raise InputError("Allowed IP ranges must be public IPv4 networks from /24 to /32.")


def network_cidr(value, label):
    if isinstance(value, str) and re.fullmatch(r"[0-9.]+/(?:1[6-9]|2[0-9]|30)", value):
        try:
            return ipaddress.IPv4Network(value)
        except ValueError:
            pass
    raise InputError(f"{label} must be an IPv4 network CIDR from /16 to /30.")


def check_new_network(inputs):
    vcn = network_cidr(inputs.get("new_vcn_cidr"), "VCN")
    subnet = network_cidr(inputs.get("new_subnet_cidr"), "Private subnet")
    if not subnet.subnet_of(vcn):
        raise InputError("The new subnet CIDR must fit inside the new VCN CIDR.")


def check_existing_network(client, inputs, tenancy_id):
    from oci.exceptions import ServiceError

    compartment = inputs.get("existing_network_compartment_id", "")
    vcn_id = inputs.get("existing_vcn_id", "")
    subnet_id = inputs.get("existing_subnet_id", "")
    if not (compartment == tenancy_id or compartment.startswith("ocid1.compartment.")):
        raise InputError("Select the compartment containing the existing VCN.")
    if not (vcn_id.startswith("ocid1.vcn.") and subnet_id.startswith("ocid1.subnet.")):
        raise InputError("Select an existing VCN and private subnet.")
    try:
        vcn = client.get_vcn(vcn_id).data
        subnet = client.get_subnet(subnet_id).data
    except ServiceError:
        raise InputError("The selected VCN or subnet could not be read in this region.") from None
    if vcn.compartment_id != compartment or vcn.lifecycle_state != "AVAILABLE":
        raise InputError("The existing VCN must be available in the selected network compartment.")
    if subnet.vcn_id != vcn.id or subnet.lifecycle_state != "AVAILABLE" or not subnet.prohibit_public_ip_on_vnic:
        raise InputError("The existing subnet must be private, available, and part of the selected VCN.")


def check_existing_application(client, context):
    from oci.exceptions import ServiceError

    inputs = context["inputs"]
    application_id = inputs.get("existing_function_application_id", "")
    if context["compartment_mode"] != "existing" or inputs["network_mode"] != "existing":
        raise InputError("Reusing a Functions application requires an existing deployment compartment and private subnet.")
    if not re.fullmatch(r"ocid1\.fnapp\.[a-z0-9.-]+", application_id):
        raise InputError("Select an existing Functions application.")
    try:
        application = client.get_application(application_id).data
    except ServiceError:
        raise InputError("The selected Functions application could not be read in this region. Check FN_APP_READ.") from None
    if application.compartment_id != context["compartment"] or application.lifecycle_state != "ACTIVE":
        raise InputError("Select an active Functions application in the deployment compartment.")
    if set(application.subnet_ids or []) != {inputs["existing_subnet_id"]}:
        raise InputError("The selected private subnet must be the only subnet attached to the Functions application.")
    if application.shape != "GENERIC_X86":
        raise InputError("Select an x86 Functions application compatible with the Invoice Extractor image.")
    if application.image_policy_config and application.image_policy_config.is_policy_enabled:
        raise InputError("Select a Functions application that accepts the unsigned Invoice Extractor image.")
    try:
        functions = client.list_functions(application_id, display_name="extract", limit=1).data
    except ServiceError:
        raise InputError("Functions could not be listed in the selected application. Check FN_FUNCTION_LIST.") from None
    if functions:
        raise InputError("The selected Functions application already contains a function named extract.")


def check_bucket(client, context):
    inputs = context["inputs"]
    namespace = client.get_namespace().data
    existing = inputs["bucket_mode"] == "existing"
    name = inputs["existing_bucket_name"] if existing else inputs["new_bucket_name"]
    import oci
    try:
        bucket = client.get_bucket(namespace, name).data
    except oci.exceptions.ServiceError as exc:
        if exc.status == 404 and not existing:
            return
        raise InputError("The selected bucket could not be read with these credentials.") from None
    if not existing:
        raise InputError("This bucket name is already in use. Choose another name or select Use existing bucket.")
    if context["compartment_mode"] == "existing" and bucket.compartment_id != context["compartment"]:
        raise InputError("Select a bucket in the chosen compartment.")
    if (bucket.public_access_type != "NoPublicAccess" or bucket.storage_tier != "Standard"
            or bucket.is_read_only or not bucket.object_events_enabled):
        raise InputError("Select a writable, private Standard bucket with object events enabled.")


def check_inputs(context):
    import oci

    inputs = context["inputs"]
    network_mode = inputs.get("network_mode")
    if network_mode not in ("new", "existing"):
        raise InputError("Select a new or an existing Function network.")
    application_mode = inputs.get("function_application_mode", "new")
    if application_mode not in ("new", "existing"):
        raise InputError("Select a new or an existing Functions application.")
    if inputs.get("iam_policy_mode", "create") not in ("create", "existing"):
        raise InputError("Choose Create IAM policies or Use existing IAM policies.")
    validate_query_profile(inputs, context.get("region"))
    if network_mode == "new":
        check_new_network(inputs)
    if inputs["autonomous_database_mode"] == "new":
        check_cidrs(inputs["access_cidrs"])
        secret_inputs = context_file("DEPLOY_STUDIO_SECRETS")["inputs"]
        if not password_valid(secret_inputs["autonomous_database_admin_password"], "ADMIN"):
            raise InputError("Use 12 to 30 characters with uppercase, lowercase and a digit for the database admin password.")
    for path in [ROOT / "database" / f"{name}.sql" for name in SQL_FILES] + [ROOT / "apex/f100.sql", ROOT / "source/invoice-catalog.json"]:
        if not path.is_file() or not path.stat().st_size:
            raise InputError(f"Missing installation file: {path.name}.")
    cfg = config_for(context["region"])
    if network_mode == "existing":
        check_existing_network(oci.core.VirtualNetworkClient(cfg), inputs, cfg["tenancy"])
    if application_mode == "existing":
        check_existing_application(oci.functions.FunctionsManagementClient(cfg), context)
    check_bucket(oci.object_storage.ObjectStorageClient(cfg), context)
    if inputs["autonomous_database_mode"] == "existing":
        import oracledb
        from deploy.hooks.database_target import check_existing_principal, check_install_target, existing_dsn

        database = oci.database.DatabaseClient(cfg).get_autonomous_database(inputs["existing_autonomous_database_id"]).data
        scope = context["compartment"] if context["compartment_mode"] == "existing" else None
        dsn = existing_dsn(database, scope)
        secret_inputs = context_file("DEPLOY_STUDIO_SECRETS")["inputs"]
        password = secret_inputs["autonomous_database_admin_password"]
        with oracledb.connect(user="ADMIN", password=password, dsn=dsn, ssl_server_dn_match=True,
                              tcp_connect_timeout=10) as admin:
            check_existing_principal(admin)
            check_install_target(admin, context["deployment_id"])


def main():
    path = Path(os.environ["DEPLOY_STUDIO_RESULT"])
    from deploy.hooks.database_target import DatabaseTargetError
    try:
        context = context_file("DEPLOY_STUDIO_CONTEXT")
        check_inputs(context)
        status, message = "passed", "Network, Functions settings, bucket, database settings and release files verified."
    except Exception as exc:
        # Keep OCI error bodies and Vault values outside the deployment history.
        status = "failed"
        message = str(exc) if isinstance(exc, (InputError, DatabaseTargetError)) else "Check OCI access, database credentials and connectivity from the installer."
    events = [{"name": "Invoice Extractor", "status": status, "message": message}]
    if status == "passed" and context["inputs"].get("iam_policy_mode") == "existing":
        events.append({
            "name": "Existing IAM policies",
            "status": "warning",
            "message": (
                "This stack will not create policies. Before deploying, confirm that your tenant permits Events and "
                "the database to invoke the Function, the database to upload and read original ZIPs, and the Function to read and invoke "
                "itself and read the source objects and runtime secret. Validate does not verify these grants."
            ),
        })
    path.write_text(json.dumps({"events": events}), encoding="utf-8")
    return int(status == "failed")


if __name__ == "__main__":
    raise SystemExit(main())
