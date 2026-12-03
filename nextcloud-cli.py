#!/usr/bin/env python3
"""
Netzint CLI – Nextcloud update

Updates an existing installation from this repository (docker-compose.yml +
nextcloud.env) step by step to newer Nextcloud versions and optionally
updates Postgres/Redis (within their major version) and the nginx image.
New installations are set up manually, see README.md.
"""

import os
import gzip
import shutil
import tempfile
import re
import json
import time
import requests
import docker
import yaml
import subprocess
from packaging.version import Version, InvalidVersion
from InquirerPy import prompt
from rich.console import Console
from rich.prompt import Prompt, Confirm

console = Console()

# ─── Constants ───────────────────────────────────────────────

NEXTCLOUD_REPO = "library/nextcloud"
POSTGRES_REPO  = "library/postgres"
REDIS_REPO     = "library/redis"
MAX_PAGE = 100  # Maximum number of pages to load

# ─── Docker Hub Version Fetching ───────────────────────────────

def fetch_nextcloud_fpm_versions():
    """
    Fetch up to 100 tags for Nextcloud (FPM variants) from Docker Hub and return
    up to 10 distinct major versions (sorted in descending order).
    Only valid version tags are returned – "latest" is never used.
    """
    console.print("[bright_blue]🔎 Fetching Nextcloud-FPM versions from Docker Hub...[/bright_blue]")
    all_fpm_versions = []
    try:
        page = 1
        page_size = 50
        while page <= MAX_PAGE and len(all_fpm_versions) < 100:
            url = f"https://hub.docker.com/v2/repositories/{NEXTCLOUD_REPO}/tags?page_size={page_size}&page={page}"
            resp = requests.get(url, timeout=10)
            resp.raise_for_status()
            data = resp.json()
            results = data.get("results", [])
            if not results:
                break
            for item in results:
                tag_name = item.get("name", "")
                # Skip unwanted tags
                if any(sub in tag_name for sub in ["apache", "windows", "rc", "beta"]):
                    continue
                if "fpm" not in tag_name:
                    continue
                try:
                    core_ver = tag_name.replace("-fpm", "")
                    Version(core_ver)
                    all_fpm_versions.append(tag_name)
                except InvalidVersion:
                    continue
            if not data.get("next"):
                break
            page += 1

        def parse_core(tag):
            return Version(tag.replace("-fpm", ""))
        sorted_tags = sorted(set(all_fpm_versions), key=lambda x: parse_core(x), reverse=True)
        distinct_majors = {}
        for full_tag in sorted_tags:
            core = parse_core(full_tag)
            if core.major not in distinct_majors:
                distinct_majors[core.major] = full_tag
            if len(distinct_majors) >= 10:
                break
        final_list = list(distinct_majors.values())
        # Return in descending order by default.
        final_list = sorted(final_list, key=lambda x: parse_core(x), reverse=True)
        return final_list
    except Exception as e:
        console.print(f"[bright_red]Error fetching Nextcloud-FPM versions: {e}[/bright_red]")
        return []

# ─── Menu ─────────────────────────────────────────────────────

def default_base_path():
    """The directory of this script if it contains the installation, else /srv/docker/nextcloud/."""
    script_dir = os.path.dirname(os.path.abspath(__file__))
    if os.path.exists(os.path.join(script_dir, "docker-compose.yml")):
        return script_dir
    return "/srv/docker/nextcloud/"


def start_menu():
    """Shows the banner and asks for the base path of the installation."""
    art = r"""
    _   __     __        _       __     ____             __                ________    ____
   / | / /__  / /_____  (_)___  / /_   / __ \____  _____/ /_____  _____   / ____/ /   /  _/
  /  |/ / _ \/ __/_  / / / __ \/ __/  / / / / __ \/ ___/ //_/ _ \/ ___/  / /   / /    / /  
 / /|  /  __/ /_  / /_/ / / / / /_   / /_/ / /_/ / /__/ ,< /  __/ /     / /___/ /____/ /   
/_/ |_/\___/\__/ /___/_/_/ /_/\__/  /_____/\____/\___/_/|_|\___/_/      \____/_____/___/   
    """
    console.print(art, style="bright_blue")
    return Prompt.ask("[bright_blue]Base path of the Nextcloud installation[/bright_blue]",
                      default=default_base_path())

# ─── Update Process ───────────────────────────────────────────────

NC_FPM_TAG = re.compile(r"^(\d+)\.(\d+)\.(\d+)-fpm$")
SEMVER_TAG = re.compile(r"^\d+(\.\d+)+$")
NC_SERVICES = ("nextcloud-fpm", "nextcloud-cron")
NC_LOCAL_IMAGE = "localhost/nextcloud-fpm-smb"
# ${VAR}, ${VAR:-default} or ${VAR-default} in an image reference
ENV_REF = re.compile(r"\$\{(\w+)(?::?-([^}]*))?\}")


def compose_base_cmd(base_path):
    """
    Returns the docker compose command for the installation in base_path.
    Uses `docker compose` (v2) if available, otherwise `docker-compose` (v1).
    Includes docker-compose.talk-hpb.yml when Talk HPB is set up, so that the
    nginx config mount and the HPB container survive an update.
    """
    if subprocess.run(["docker", "compose", "version"], stdout=subprocess.DEVNULL,
                      stderr=subprocess.DEVNULL).returncode == 0:
        cmd = ["docker", "compose"]
    else:
        cmd = ["docker-compose"]
    cmd += ["-f", os.path.join(base_path, "docker-compose.yml")]
    # ${NEXTCLOUD_VERSION} is read from .env (symlink to nextcloud.env in the repo layout)
    nc_env = os.path.join(base_path, "nextcloud.env")
    if not os.path.exists(os.path.join(base_path, ".env")) and os.path.exists(nc_env):
        cmd += ["--env-file", nc_env]
    hpb_file = os.path.join(base_path, "docker-compose.talk-hpb.yml")
    if os.path.exists(hpb_file) and os.path.exists(os.path.join(base_path, "talk-hpb.env")):
        cmd += ["-f", hpb_file]
    return cmd


def run_compose(base_path, *args):
    """Runs a docker compose command in base_path. Returns True on success, prints stderr on failure."""
    cmd = compose_base_cmd(base_path) + list(args)
    result = subprocess.run(cmd, cwd=base_path, stdout=subprocess.DEVNULL,
                            stderr=subprocess.PIPE, text=True)
    if result.returncode != 0:
        console.print(f"[bright_red]Command failed: {' '.join(cmd)}[/bright_red]")
        if result.stderr:
            console.print(result.stderr.strip(), markup=False)
        return False
    return True


def fetch_tags(docker_repo, name_filter):
    """Returns all tag names of docker_repo containing name_filter (Docker Hub name filter)."""
    tags = []
    url = f"https://hub.docker.com/v2/repositories/{docker_repo}/tags"
    params = {"page_size": 100, "name": name_filter}
    for _ in range(MAX_PAGE):
        resp = requests.get(url, params=params, timeout=15)
        resp.raise_for_status()
        data = resp.json()
        tags += [item.get("name", "") for item in data.get("results", [])]
        url, params = data.get("next"), None
        if not url:
            break
    return tags


def latest_nextcloud_fpm_for_major(major):
    """Returns the newest 'X.Y.Z-fpm' tag of the given Nextcloud major, or None."""
    candidates = [t for t in fetch_tags(NEXTCLOUD_REPO, f"{major}.")
                  if (m := NC_FPM_TAG.match(t)) and int(m.group(1)) == major]
    if not candidates:
        return None
    return max(candidates, key=lambda t: Version(t.replace("-fpm", "")))


def latest_semver_for_major(docker_repo, major):
    """Returns the newest plain SemVer tag (e.g. '16.16') of the given major, or None."""
    candidates = [t for t in fetch_tags(docker_repo, f"{major}.")
                  if SEMVER_TAG.match(t) and Version(t).major == major]
    if not candidates:
        return None
    return max(candidates, key=Version)


def build_update_path(installed_version):
    """
    Builds the sequential update path starting at installed_version: the newest
    patch release of the current major, then the newest release of every following
    major. Nextcloud does not support skipping majors, so a missing major aborts.
    """
    installed = Version(installed_version.replace("-fpm", ""))
    newest = fetch_nextcloud_fpm_versions()
    if not newest:
        raise RuntimeError("Could not fetch Nextcloud versions from Docker Hub.")
    latest_major = Version(newest[0].replace("-fpm", "")).major
    path = []
    for major in range(installed.major, latest_major + 1):
        tag = latest_nextcloud_fpm_for_major(major)
        if tag is None:
            raise RuntimeError(f"No release found for Nextcloud {major} – refusing to skip a major version.")
        if Version(tag.replace("-fpm", "")) > installed:
            path.append(tag)
    return path


def find_container(name):
    """Returns the running container with exactly this name (fallback: name contains it), or None."""
    client = docker.from_env()
    containers = client.containers.list()
    for container in containers:
        if container.name == name:
            return container
    for container in containers:
        if name in container.name:
            return container
    return None


def detect_version(container_name):
    """Detects the image tag of the running container (e.g. '30.0.8-fpm')."""
    try:
        container = find_container(container_name)
    except Exception as e:
        console.print(f"[bright_red]Error detecting version: {e}[/bright_red]")
        return "unknown"
    if container is None:
        console.print(f"[bright_red]Container '{container_name}' not found![/bright_red]")
        return "unknown"
    version = container.attrs["Config"]["Image"].rsplit(":", 1)[-1]
    console.print(f"[bright_green]Version of '{container_name}': {version}[/bright_green]")
    return version


def read_env(env_path):
    """Reads KEY=value lines of an env file into a dict (missing file -> empty dict)."""
    values = {}
    try:
        with open(env_path) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    key, value = line.split("=", 1)
                    values[key.strip()] = value.strip().strip("\"'")
    except OSError:
        pass
    return values


def set_env_value(env_path, key, value):
    """Sets KEY=value in an env file (replaces the existing line or appends it)."""
    with open(env_path) as f:
        lines = f.read().splitlines()
    for i, line in enumerate(lines):
        if line.startswith(f"{key}="):
            lines[i] = f"{key}={value}"
            break
    else:
        lines.append(f"{key}={value}")
    with open(env_path, "w") as f:
        f.write("\n".join(lines) + "\n")


def load_compose_services(base_path):
    """Returns the services dict of docker-compose.yml."""
    with open(os.path.join(base_path, "docker-compose.yml")) as f:
        return (yaml.safe_load(f) or {}).get("services", {})


def resolve_image(base_path, service):
    """Returns the image of a service with ${VAR} references resolved from nextcloud.env, or None."""
    image = load_compose_services(base_path).get(service, {}).get("image")
    if not image:
        return None
    env = {**read_env(os.path.join(base_path, "nextcloud.env")), **read_env(os.path.join(base_path, ".env"))}
    # same precedence as compose: shell environment first, then the env file, then the default
    return ENV_REF.sub(lambda m: os.environ.get(m.group(1)) or env.get(m.group(1)) or (m.group(2) or ""), image)


def set_service_tag(base_path, services, new_tag):
    """
    Sets the image tag of the given services to new_tag.
    If an image uses a variable (e.g. ${NEXTCLOUD_VERSION}-fpm, ${POSTGRES_VERSION:-16.8}),
    the variable is set in nextcloud.env, so the tracked docker-compose.yml stays
    unchanged and `git pull` keeps working. Otherwise docker-compose.yml is rewritten
    (older layouts). Returns True on success.
    """
    compose_file = os.path.join(base_path, "docker-compose.yml")
    try:
        compose_services = load_compose_services(base_path)
        images = [compose_services[s]["image"] for s in services if s in compose_services]
        refs = [(m, img) for img in images if (m := ENV_REF.search(img))]
        if refs:
            m, img = refs[0]
            suffix = img[m.end():]  # e.g. "-fpm"
            value = new_tag[:-len(suffix)] if suffix and new_tag.endswith(suffix) else new_tag
            set_env_value(os.path.join(base_path, "nextcloud.env"), m.group(1), value)
            console.print(f"[bright_green]{m.group(1)} set to {value} in nextcloud.env.[/bright_green]")
            return True
        with open(compose_file) as f:
            compose_data = yaml.safe_load(f)
        for s in services:
            if s in compose_data["services"]:
                repo = compose_data["services"][s]["image"].rsplit(":", 1)[0]
                compose_data["services"][s]["image"] = f"{repo}:{new_tag}"
        with open(compose_file, "w") as f:
            yaml.dump(compose_data, f, default_flow_style=False, sort_keys=False)
        console.print(f"[bright_green]{', '.join(services)} set to {new_tag} in docker-compose.yml.[/bright_green]")
        return True
    except Exception as e:
        console.print(f"[bright_red]Error updating image tag for {', '.join(services)}: {e}[/bright_red]")
        return False


def occ(container, *args, capture=False):
    """Runs an occ command as www-data in the given container."""
    return subprocess.run(["docker", "exec", "--user", "www-data", container, "php", "occ", *args],
                          stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
                          stderr=subprocess.PIPE, text=True)


def wait_for_nextcloud_status(expected_version=None, container="nextcloud-fpm", timeout=1800):
    """
    Waits until Nextcloud is installed, out of maintenance mode, needs no DB upgrade
    and (if given) runs expected_version. The version check matters because the
    container entrypoint first syncs the new code into the volume – until then
    `occ status` still reports the old version as ready.
    Uses `occ status` inside the container, so it works independent of ports/certificates.
    Returns True when ready, False on timeout.
    """
    expected = expected_version.replace("-fpm", "") if expected_version else None
    console.print("[bright_blue]Waiting for Nextcloud to be ready...[/bright_blue]")
    deadline = time.time() + timeout
    while time.time() < deadline:
        result = occ(container, "status", "--output=json", capture=True)
        if result.returncode == 0:
            try:
                status = json.loads(result.stdout)
                version_ok = expected is None or status.get("versionstring") == expected
                if (version_ok and status.get("installed") and not status.get("maintenance")
                        and not status.get("needsDbUpgrade")):
                    return True
            except json.JSONDecodeError:
                pass
        time.sleep(10)
    console.print(f"[bright_red]Nextcloud was not ready after {timeout // 60} minutes.[/bright_red]")
    return False


def run_occ_commands(container="nextcloud-fpm"):
    """Runs the post-update OCC commands and reports each failure."""
    commands = [
        ("upgrade",),
        ("db:add-missing-indices",),
        ("db:add-missing-columns",),
        ("db:add-missing-primary-keys",),
        ("maintenance:repair", "--include-expensive"),
    ]
    ok = True
    for args in commands:
        console.print(f"[bright_blue]occ {' '.join(args)}[/bright_blue]")
        result = occ(container, *args, capture=True)
        if result.returncode != 0:
            ok = False
            console.print(f"[bright_red]occ {' '.join(args)} failed:[/bright_red]")
            console.print((result.stderr or result.stdout).strip(), markup=False)
    return ok


RESTORE_TEMPLATE = """Wiederherstellung von Nextcloud {version} (Backup {stamp})
=================================================================

Enthalten: Datenbank (database.sql.gz) und alles unter /var/www/html außer
data/ (Code, config/, apps/, custom_apps/, themes/) in files.tar.gz.
NICHT enthalten: die Benutzerdateien in data/nc_data/data. Updates ändern sie
nicht, für den Fall eines Plattenschadens braucht es trotzdem ein eigenes Backup.

Im Installationsordner ({base_path}) ausführen:

  cd {base_path}
  B=backups/{name}

  C="{compose}"

  # 1. Alles stoppen
  $C down

  # 2. Version zurücksetzen und Image bauen
  sed -i 's/^NEXTCLOUD_VERSION=.*/NEXTCLOUD_VERSION={version}/' nextcloud.env
  $C build nextcloud-fpm nextcloud-cron

  # 3. Code und Konfiguration zurückspielen (data/ bleibt unberührt). Läuft im
  #    Nextcloud-Image, damit die Dateien wieder www-data gehören.
  $C run --rm --no-deps -v "$PWD/$B:/backup:ro" --entrypoint sh nextcloud-fpm \\
    -c 'cd /var/www/html && find . -mindepth 1 -maxdepth 1 ! -name data -exec rm -rf {{}} + && tar xzf /backup/files.tar.gz \\
        && find . -mindepth 1 -maxdepth 1 ! -name data -exec chown -R www-data:www-data {{}} + && chown www-data:www-data .'

  # 4. Datenbank zurückspielen
  $C up -d nextcloud-postgres
  until docker exec nextcloud-postgres sh -c 'pg_isready -U "$POSTGRES_USER"' >/dev/null 2>&1; do sleep 2; done
  docker exec nextcloud-postgres sh -c 'dropdb -U "$POSTGRES_USER" "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'
  gunzip -c $B/database.sql.gz | docker exec -i nextcloud-postgres sh -c 'psql -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" "$POSTGRES_DB"' > /dev/null

  # 5. Starten und Wartungsmodus beenden (das Backup wurde im Wartungsmodus erstellt)
  $C up -d
  until docker exec --user www-data nextcloud-fpm php occ status >/dev/null 2>&1; do sleep 5; done
  docker exec --user www-data nextcloud-fpm php occ maintenance:mode --off
  docker exec --user www-data nextcloud-fpm php occ status
"""


def stream_to_file(cmd, target, compress=False, ok_codes=(0,)):
    """Runs cmd and writes its stdout (gzip-compressed if compress) to target. Returns (ok, error)."""
    proc = None
    try:
        with tempfile.TemporaryFile() as err_file, open(target, "wb") as raw:
            os.chmod(target, 0o600)
            out = gzip.GzipFile(fileobj=raw, mode="wb") if compress else raw
            # stderr goes to a file so a chatty command cannot block on a full pipe
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err_file)
            written = 0
            for chunk in iter(lambda: proc.stdout.read(1024 * 1024), b""):
                out.write(chunk)
                written += len(chunk)
            if compress:
                out.close()
            code = proc.wait()
            err_file.seek(0)
            stderr = err_file.read().decode(errors="replace").strip()
        if code not in ok_codes or written == 0:
            return False, stderr or "empty output"
        return True, ""
    except OSError as e:
        if proc and proc.poll() is None:
            proc.kill()
            proc.wait()
        return False, str(e)


def container_output(container, *cmd):
    """Runs a command in a container and returns its stdout, or None on failure."""
    result = subprocess.run(["docker", "exec", container, *cmd],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    return result.stdout.strip() if result.returncode == 0 else None


def estimate_backup_bytes():
    """Uncompressed size of the database plus /var/www/html without data/ (upper bound), or None."""
    db = container_output("nextcloud-postgres", "sh", "-c",
                          'psql -tA -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "select pg_database_size(current_database())"')
    files = container_output("nextcloud-fpm", "du", "-sb", "--exclude=./data", "/var/www/html")
    try:
        return int(db) + int(files.split()[0])
    except (TypeError, ValueError, AttributeError):
        return None


def maintenance_enabled():
    """True/False for the maintenance mode, None if Nextcloud does not answer."""
    result = occ("nextcloud-fpm", "status", "--output=json", capture=True)
    try:
        return bool(json.loads(result.stdout).get("maintenance"))
    except (json.JSONDecodeError, TypeError):
        return None


def backup_installation(base_path, version):
    """
    Full backup before an update, in base_path/backups/<timestamp>-<version>/:
      - database.sql.gz  pg_dump of the Nextcloud database
      - files.tar.gz     /var/www/html without data/ (code, config, apps, themes)
      - RESTORE.txt      exact commands to roll back to this version
    Nextcloud is in maintenance mode while the backup runs, so database and
    files match. Returns True on success.
    """
    version = version.replace("-fpm", "")
    backups_root = os.path.join(base_path, "backups")
    os.makedirs(backups_root, exist_ok=True)

    needed = estimate_backup_bytes()
    free = shutil.disk_usage(backups_root).free
    if needed is not None and free < needed + 1024 ** 3:
        console.print(f"[bright_red]Not enough disk space for the backup: {free / 1024 ** 3:.1f} GB free, "
                      f"up to {needed / 1024 ** 3:.1f} GB (+1 GB reserve) needed in {backups_root}.[/bright_red]")
        console.print("[bright_yellow]Delete old folders in backups/ and try again.[/bright_yellow]")
        return False

    was_in_maintenance = maintenance_enabled()
    if was_in_maintenance is None:
        console.print("[bright_red]Nextcloud does not answer (occ status) – cannot create a consistent backup.[/bright_red]")
        return False
    if was_in_maintenance:
        console.print("[bright_yellow]Nextcloud is already in maintenance mode, it stays that way.[/bright_yellow]")
    elif occ("nextcloud-fpm", "maintenance:mode", "--on").returncode != 0:
        console.print("[bright_red]Could not enable maintenance mode – backup aborted.[/bright_red]")
        return False

    stamp = time.strftime("%Y%m%d-%H%M%S")
    name = f"{stamp}-{version}"
    backup_dir = os.path.join(backups_root, name)
    os.makedirs(backup_dir, mode=0o700, exist_ok=True)
    console.print(f"[bright_blue]Creating backup in {backup_dir} (maintenance mode on)...[/bright_blue]")
    try:
        ok, err = stream_to_file(
            ["docker", "exec", "nextcloud-postgres", "sh", "-c",
             'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"'],
            os.path.join(backup_dir, "database.sql.gz"), compress=True)
        if ok:
            # tar exit code 1 = "file changed as we read it", harmless in maintenance mode
            ok, err = stream_to_file(
                ["docker", "exec", "nextcloud-fpm", "tar", "-C", "/var/www/html",
                 "--exclude=./data", "-czf", "-", "."],
                os.path.join(backup_dir, "files.tar.gz"), ok_codes=(0, 1))
    finally:
        if not was_in_maintenance and occ("nextcloud-fpm", "maintenance:mode", "--off").returncode != 0:
            console.print("[bright_red]Could not disable maintenance mode! Run: "
                          "docker exec --user www-data nextcloud-fpm php occ maintenance:mode --off[/bright_red]")

    if not ok:
        console.print(f"[bright_red]Backup failed: {err}[/bright_red]")
        shutil.rmtree(backup_dir, ignore_errors=True)
        return False
    compose = " ".join(compose_base_cmd(base_path))
    with open(os.path.join(backup_dir, "RESTORE.txt"), "w") as f:
        f.write(RESTORE_TEMPLATE.format(version=version, stamp=stamp, name=name, compose=compose,
                                        base_path=os.path.abspath(base_path)))
    size = sum(os.path.getsize(os.path.join(backup_dir, n)) for n in os.listdir(backup_dir))
    console.print(f"[bright_green]Backup created ({size / 1024 / 1024:.0f} MB). "
                  f"Rollback instructions: {os.path.join(backup_dir, 'RESTORE.txt')}[/bright_green]")
    others = sorted(d for d in os.listdir(backups_root)
                    if d != name and os.path.isdir(os.path.join(backups_root, d)))
    if len(others) >= 3:
        console.print(f"[bright_yellow]{len(others) + 1} backups in {backups_root}. "
                      f"Old ones are not deleted automatically, e.g.: rm -rf {os.path.join(backups_root, others[0])}[/bright_yellow]")
    return True


def fetch_nextcloud_images(base_path, pull=True):
    """
    Provides the images for the Nextcloud services: builds them when the compose
    file has a build section (repo layout, image with smbclient + FPM tuning,
    base image refreshed with --pull unless pull=False), otherwise pulls them
    (older layouts).
    Returns True on success.
    """
    try:
        compose_services = load_compose_services(base_path)
    except (OSError, yaml.YAMLError) as e:
        console.print(f"[bright_red]Cannot read docker-compose.yml: {e}[/bright_red]")
        return False
    present = [s for s in NC_SERVICES if s in compose_services]
    to_build = [s for s in present if "build" in compose_services[s]]
    to_pull = [s for s in present if s not in to_build]
    if to_build:
        console.print("[bright_blue]Building Nextcloud image (this can take a few minutes)...[/bright_blue]")
        if not run_compose(base_path, "build", *(["--pull"] if pull else []), *to_build):
            return False
    if to_pull and pull:
        console.print("[bright_blue]Pulling new images...[/bright_blue]")
        if not run_compose(base_path, "pull", *to_pull):
            return False
    return True


def sync_nextcloud_containers(base_path, installed_version):
    """
    Offers to recreate the containers when the running nextcloud-fpm container does
    not use the current image from docker-compose.yml:
      - a different image name (e.g. after `git pull` switched from nextcloud:X-fpm
        to the locally built image with smbclient), or
      - the same name, but the files in nextcloud-fpm/ differ from the copy the
        image carries in /usr/local/share/nextcloud-fpm-build/.
    """
    try:
        expected = resolve_image(base_path, "nextcloud-fpm")
        container = find_container("nextcloud-fpm")
        has_build = "build" in load_compose_services(base_path).get("nextcloud-fpm", {})
    except Exception as e:
        console.print(f"[bright_yellow]Could not compare the running image with docker-compose.yml: {e}[/bright_yellow]")
        return
    if not expected or container is None:
        return
    running = container.attrs["Config"]["Image"]
    if running != expected:
        console.print(f"[bright_yellow]nextcloud-fpm runs '{running}', docker-compose.yml defines '{expected}'.[/bright_yellow]")
        if not Confirm.ask("[bright_blue]Build the image and recreate the containers now?[/bright_blue]", default=True):
            return
        if not fetch_nextcloud_images(base_path):
            return
    else:
        if not has_build or not build_files_changed(base_path, container):
            return
        console.print("[bright_yellow]nextcloud-fpm/ changed since the image was built (e.g. after git pull).[/bright_yellow]")
        if not Confirm.ask("[bright_blue]Rebuild the image and recreate the containers now?[/bright_blue]", default=True):
            return
        if not fetch_nextcloud_images(base_path):
            return
    # current nginx image as well (needed for the include dir / http2 in nginx.conf)
    run_compose(base_path, "pull", "nextcloud-nginx")
    if not run_compose(base_path, "up", "-d"):
        print_start_failure_hint()
        return
    if wait_for_nextcloud_status(installed_version):
        console.print("[bright_green]Containers recreated with the current image.[/bright_green]")


def build_files_changed(base_path, container):
    """
    True when the files in nextcloud-fpm/ differ from the copy inside the running
    image (/usr/local/share/nextcloud-fpm-build/). Images built before that copy
    existed count as changed.
    """
    build_dir = os.path.join(base_path, "nextcloud-fpm")
    try:
        local = sorted(f for f in os.listdir(build_dir)
                       if not f.startswith(".") and os.path.isfile(os.path.join(build_dir, f)))
    except OSError:
        return False
    for name in local:
        with open(os.path.join(build_dir, name), "rb") as f:
            wanted = f.read()
        result = container.exec_run(["cat", f"/usr/local/share/nextcloud-fpm-build/{name}"])
        if result.exit_code != 0 or result.output != wanted:
            return True
    return False


def print_start_failure_hint():
    console.print("[bright_red]Containers could not be started. Check: docker compose ps / docker compose logs[/bright_red]")
    console.print("[bright_yellow]NEXTCLOUD_VERSION in nextcloud.env already points to the new version. "
                  "To roll back, follow RESTORE.txt in the newest folder under backups/.[/bright_yellow]")


def check_nginx():
    """Warns when nextcloud-nginx is not running or its configuration is invalid."""
    time.sleep(3)
    try:
        container = find_container("nextcloud-nginx")
    except Exception:
        return
    if container is None or container.status != "running":
        console.print("[bright_red]nextcloud-nginx is not running! Check: docker logs nextcloud-nginx[/bright_red]")
        console.print("[bright_yellow]Often fixed by: docker compose pull nextcloud-nginx && docker compose up -d nextcloud-nginx[/bright_yellow]")
        return
    result = subprocess.run(["docker", "exec", "nextcloud-nginx", "nginx", "-t"],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if result.returncode != 0:
        console.print("[bright_red]nginx configuration test failed:[/bright_red]")
        console.print(result.stdout.strip(), markup=False)
    else:
        console.print("[bright_green]nginx is running, configuration OK.[/bright_green]")


def remove_unused_nextcloud_images():
    """Offers to delete Nextcloud images that no container uses anymore (each one is ~1-2 GB)."""
    try:
        client = docker.from_env()
        used = {c.attrs.get("Image") for c in client.containers.list(all=True)}
        # only our local images and plain nextcloud:X.Y.Z-fpm (old layout / build base)
        old = [img for name in (NC_LOCAL_IMAGE, "nextcloud") for img in client.images.list(name=name)
               if img.id not in used
               and all(t.startswith(NC_LOCAL_IMAGE + ":") or NC_FPM_TAG.match(t.split(":", 1)[1])
                       for t in img.tags)]
    except Exception as e:
        console.print(f"[bright_yellow]Could not list images: {e}[/bright_yellow]")
        return
    old = list({img.id: img for img in old}.values())
    if not old:
        return
    tags = [t for img in old for t in img.tags] or [img.short_id for img in old]
    if not Confirm.ask(f"[bright_blue]Remove {len(old)} unused Nextcloud image(s) ({', '.join(tags)})?[/bright_blue]", default=False):
        return
    for ref in tags:
        try:
            client.images.remove(ref)  # untags; layers still needed by other images stay
        except Exception as e:
            console.print(f"[bright_yellow]Could not remove {ref}: {e}[/bright_yellow]")
    console.print("[bright_green]Unused images removed.[/bright_green]")


def run_update_process(base_path):
    """
    Executes the Nextcloud update process:
      1. Detects the currently installed version.
      2. Builds the update path (newest patch of the current major, then major by major).
      3. Asks whether to update to the latest or a specific target version.
      4. Optionally backs up the database, then updates step by step.
    """
    if not os.path.exists(os.path.join(base_path, "docker-compose.yml")):
        console.print(f"[bright_red]No docker-compose.yml found in {base_path}.[/bright_red]")
        return

    installed_version = detect_version("nextcloud-fpm")
    try:
        update_path = build_update_path(installed_version)
    except InvalidVersion:
        console.print(f"[bright_red]Cannot parse installed version '{installed_version}'.[/bright_red]")
        return
    except Exception as e:
        console.print(f"[bright_red]Error building update path: {e}[/bright_red]")
        return

    if not update_path:
        console.print("[bright_green]No newer version available for update.[/bright_green]")
        sync_nextcloud_containers(base_path, installed_version)
        return

    console.print(f"[bright_blue]Update path: {installed_version} → {' → '.join(update_path)}[/bright_blue]")
    update_mode = prompt([{
        "type": "list",
        "name": "mode",
        "message": "How would you like to update?",
        "choices": ["Update to the latest version", "Update to a specific version"],
        "default": "Update to the latest version"
    }])["mode"]

    if update_mode == "Update to a specific version":
        target_version = prompt([{
            "type": "list",
            "name": "target",
            "message": "Select the target version for Nextcloud update:",
            "choices": update_path,
            "default": update_path[-1]
        }])["target"]
        update_path = update_path[:update_path.index(target_version) + 1]

    console.print("[bright_blue]The backup contains database, code and configuration, not the user files in data/.[/bright_blue]")
    if Confirm.ask("[bright_blue]Create a backup before updating?[/bright_blue]", default=True):
        if not backup_installation(base_path, installed_version) and not Confirm.ask(
                "[bright_yellow]Backup failed. Continue anyway?[/bright_yellow]", default=False):
            return

    total_steps = len(update_path)
    previous_version = installed_version
    for step, next_version in enumerate(update_path, start=1):
        console.rule(f"Update Step {step} of {total_steps}: Upgrading to version {next_version}")
        if not set_service_tag(base_path, NC_SERVICES, next_version):
            return
        if not fetch_nextcloud_images(base_path):
            set_service_tag(base_path, NC_SERVICES, previous_version)
            console.print(f"[bright_yellow]Reverted to {previous_version}.[/bright_yellow]")
            return
        console.print("[bright_blue]Restarting containers...[/bright_blue]")
        if not run_compose(base_path, "down") or not run_compose(base_path, "up", "-d"):
            print_start_failure_hint()
            return
        if not wait_for_nextcloud_status(next_version):
            console.print("[bright_red]Stopping update. Check: docker logs nextcloud-fpm[/bright_red]")
            return
        if not run_occ_commands():
            console.print("[bright_yellow]Some OCC commands failed – please check the output above.[/bright_yellow]")
        previous_version = next_version
        console.print(f"[bright_green]Update step {step} completed: Nextcloud upgraded to version {next_version}.[/bright_green]")


def update_additional_container(service_key, docker_repo, base_path):
    """
    Updates Postgres or Redis to the newest release of the *same major version*.
    Major upgrades are not offered: a new Postgres major cannot read the old data
    directory and needs a dump/restore (pg_upgrade).
    """
    name = f"nextcloud-{service_key}"
    current = detect_version(name)
    try:
        current_ver = Version(current)
    except InvalidVersion:
        console.print(f"[bright_yellow]{service_key.capitalize()}: tag '{current}' is not a version – skipped.[/bright_yellow]")
        return
    try:
        latest = latest_semver_for_major(docker_repo, current_ver.major)
    except Exception as e:
        console.print(f"[bright_red]Error fetching versions for {service_key}: {e}[/bright_red]")
        return
    if latest is None or Version(latest) <= current_ver:
        console.print(f"[bright_green]{service_key.capitalize()} is already up-to-date within major {current_ver.major} (version {current}).[/bright_green]")
        return
    if Confirm.ask(f"[bright_blue]Update {service_key.capitalize()} from {current} to {latest}?[/bright_blue]", default=True):
        if set_service_tag(base_path, (name,), latest) and run_compose(base_path, "up", "-d", name):
            console.print(f"[bright_green]{service_key.capitalize()} updated to {latest}.[/bright_green]")


def update_nginx(base_path):
    """Pulls the current nginx image (ghcr.io/netzint/nextcloud-nginx:latest) and recreates the container."""
    if Confirm.ask("[bright_blue]Pull the latest Nginx image and recreate the container?[/bright_blue]", default=True):
        if run_compose(base_path, "pull", "nextcloud-nginx") and run_compose(base_path, "up", "-d", "nextcloud-nginx"):
            console.print("[bright_green]Nginx updated.[/bright_green]")


def run_update(base_path):
    """
    Main function for the update process:
      1. First updates Nextcloud (as above).
      2. Then asks if additional containers (Postgres, Redis, Nginx) should be updated.
    """
    console.print("[bright_blue]🚀 Nextcloud Update Process started[/bright_blue]\n")
    run_update_process(base_path)
    if Confirm.ask("[bright_blue]Do you also want to update the additional containers (Postgres, Redis, Nginx)?[/bright_blue]", default=False):
        update_additional_container("postgres", POSTGRES_REPO, base_path)
        update_additional_container("redis", REDIS_REPO, base_path)
        update_nginx(base_path)
    check_nginx()
    remove_unused_nextcloud_images()
    console.print("\n[bright_blue]Update process completed. Thank you![/bright_blue]")


# ─── Main ───────────────────────────────────────────────────────

def main():
    base_path = start_menu()
    run_update(base_path)

if __name__ == "__main__":
    main()
