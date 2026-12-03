# Setting Up and Using Python Virtual Environment (venv)

## Table of Contents
1. [System Preparation](#system-preparation)
2. [Installing the Script](#installing-the-script)
3. [Installing Nextcloud](#installing-nextcloud)
4. [Updating Nextcloud](#updating-nextcloud)
5. [Umstellung bestehender Installationen (smbclient-Image)](#umstellung-bestehender-installationen-smbclient-image)
6. [Backup and rollback](#backup-and-rollback)
7. [Leistung: PHP-FPM](#leistung-php-fpm)
8. [Zertifikat zwischen Reverse-Proxy und nginx](#zertifikat-zwischen-reverse-proxy-und-nginx)
9. [OnlyOffice Document Server Integration](#onlyoffice-document-server-integration)
10. [Nextcloud Talk High Performance Backend (Optional)](#nextcloud-talk-high-performance-backend-optional)

---

## System Preparation

### Requirements
Before proceeding, ensure you are using **Ubuntu** with the following requirements:

- **Primary disk**: 50GB
- **Secondary disk**: At least 250GB (adjust as needed for your storage requirements)

### Installing Docker
Run the following script to install Docker:

```bash
curl -fsSL https://get.docker.com -o get-docker.sh
sudo sh get-docker.sh
```

### Partitioning and Mounting the Secondary Disk

#### Checking Available Disks
Run the following command to list available disks:
```bash
fdisk -l
```
Example output:
```plaintext
Disk /dev/sda: 50 GiB, 53687091200 bytes, 104857600 sectors
Disk /dev/sdb: 250 GiB, 268435456000 bytes, 524288000 sectors
```
#### Formatting the Disk
```bash
mkfs.ext4 /dev/sdb
```
#### Retrieving the UUID
```bash
blkid
```
Example output:
```plaintext
/dev/sdb: UUID="f0fe2cb4-7dc2-4221-b2d7-43dca43a3151" BLOCK_SIZE="4096" TYPE="ext4"
```
#### Adding to fstab
Edit `/etc/fstab`:
```bash
nano /etc/fstab
```
Add the following line:
```plaintext
UUID=f0fe2cb4-7dc2-4221-b2d7-43dca43a3151 /srv/docker/nextcloud ext4 defaults 0 2
```
#### Mounting the Disk
```bash
mkdir -p /srv/docker/nextcloud
mount -a
```
Check if the disk is mounted correctly:
```bash
df -h
```
Example output:
```plaintext
/dev/sdb        246G   28K  233G   1% /srv/docker/nextcloud
```
#### Removing `lost+found` Directory
After mounting, the `lost+found` directory is automatically created on ext4 filesystems. It should be removed before proceeding:
```bash
rm -rf /srv/docker/nextcloud/lost+found
```

Continue with [Installing Nextcloud](#installing-nextcloud).

---

## Installing the Script

### Creating a Virtual Environment
```bash
python3 -m venv env
```

### Activating the Virtual Environment
```bash
source env/bin/activate  # Linux/macOS
env\Scripts\activate     # Windows
```

### Installing Dependencies
```bash
pip install -r requirements.txt
```

### Running the Script
```bash
python nextcloud-cli.py
```

### Deactivating the Virtual Environment
```bash
deactivate
```

---

## Installing Nextcloud

1. **Clone the repository**
   ```bash
   git clone https://github.com/netzint/nextcloud-cli.git /srv/docker/nextcloud
   cd /srv/docker/nextcloud
   ```
2. **Create the configuration file**
   ```bash
   cp nextcloud.env.example nextcloud.env
   ```
3. **Edit `nextcloud.env`**
   ```plaintext
   NEXTCLOUD_VERSION=34.0.6           # Nextcloud version (without "-fpm"), see "stable" on Docker Hub
   NEXTCLOUD_ADMIN_PASSWORD=YOUR_SECURE_PASSWORD
   POSTGRES_PASSWORD=YOUR_SECURE_PASSWORD
   NEXTCLOUD_TRUSTED_DOMAINS=your.domain.com
   NEXTCLOUD_URL=https://your.domain.com
   TRUSTED_PROXY=IP_OF_YOUR_REVERSE_PROXY
   ```
4. **Build the Nextcloud image and start the containers**
   ```bash
   docker compose up -d --build
   ```
   The `nextcloud-fpm` image is built locally from `nextcloud-fpm/Dockerfile`
   (official `nextcloud:<version>-fpm` plus the smbclient PHP extension and more
   PHP-FPM processes). The first build takes a few minutes, later starts are fast.
5. **Apply the base configuration** (once Nextcloud is installed)
   ```bash
   ./auto_fix.sh
   ```

Layout:
```plaintext
/srv/docker/nextcloud/
├── docker-compose.yml          # base stack
├── docker-compose.talk-hpb.yml # optional Talk HPB
├── nextcloud.env               # your settings (.env is a symlink to it)
├── nextcloud-fpm/              # Dockerfile for the local Nextcloud image
├── nextcloud-nginx/            # nginx image (built by CI, ghcr.io/netzint/nextcloud-nginx)
├── data/
│   ├── nc_data/                # Nextcloud code, config, apps and user data
│   ├── nc_postgres/
│   ├── nc_redis/
├── backups/                    # database dumps created by the update script
```

---

## Updating Nextcloud

```bash
cd /srv/docker/nextcloud
git pull
python nextcloud-cli.py
```
The script will:
- Detect the currently installed Nextcloud version
- Build the update path: newest patch of the current major, then every following major in turn (majors are never skipped)
- Optionally create a backup in `backups/<timestamp>-<version>/` (see [Backup and rollback](#backup-and-rollback))
- For every step: set `NEXTCLOUD_VERSION`, build the image (`docker compose build --pull`), restart, wait until Nextcloud is ready and run the `occ` repair commands
- Offer optional updates for PostgreSQL and Redis (only within the same major version, stored as `POSTGRES_VERSION`/`REDIS_VERSION` in `nextcloud.env`) and the nginx image
- Check that nginx is running with a valid configuration
- Offer to remove Nextcloud images that are no longer used (about 1–2 GB each)

If the build or download fails, `NEXTCLOUD_VERSION` is reset to the previous version.
Versions are only written to `nextcloud.env`; the tracked `docker-compose.yml` is never modified, so `git pull` keeps working.

---

## Umstellung bestehender Installationen (smbclient-Image)

Früher hat `nextcloud-fpm` bei **jedem Start** per `apt`/`pecl` smbclient nachinstalliert
(minutenlanger Start, abhängig vom Internet, im Cron-Container fehlte smbclient ganz).
Jetzt wird einmal ein eigenes Image gebaut. Einmalige Umstellung pro Server:

```bash
cd /srv/docker/nextcloud

# Nur wenn Talk HPB eingerichtet ist: das alte Setup-Skript hatte nginx.conf
# verändert, das blockiert sonst git pull
git checkout -- nextcloud-nginx/nginx.conf

git pull
python nextcloud-cli.py
```

Bricht `git pull` wegen `docker-compose.yml` ab, hat eine ältere Version des Skripts dort
Postgres-/Redis-Versionen eingetragen. Diese Versionen nach `nextcloud.env` übernehmen und die
Datei zurücksetzen (sonst würde Postgres/Redis auf den Standard im Repo zurückfallen):

```bash
for svc in postgres redis; do
  v=$(grep -oE "image: ${svc}:[0-9.]+" docker-compose.yml | cut -d: -f3)
  [ -n "$v" ] && echo "$(echo $svc | tr a-z A-Z)_VERSION=$v" >> nextcloud.env
done
git checkout -- docker-compose.yml
git pull
```

Gibt es kein Nextcloud-Update, erkennt das Skript, dass der laufende Container noch das
alte Image nutzt (oder dass sich `nextcloud-fpm/` seit dem Bau geändert hat), und bietet an,
das Image zu bauen und die Container neu zu erstellen. Von Hand geht es so:

```bash
docker compose build --pull nextcloud-fpm nextcloud-cron
docker compose pull nextcloud-nginx
docker compose up -d          # mit Talk HPB: -f docker-compose.yml -f docker-compose.talk-hpb.yml
```

Mit Talk HPB danach einmal `./configure_talk_hpb.sh` ausführen (siehe unten).

---

## Backup and rollback

Vor dem Update fragt `nextcloud-cli.py` nach einem Backup. Nextcloud geht dafür kurz in
den Wartungsmodus, damit Datenbank und Dateien zusammenpassen. Ergebnis in
`backups/<zeitstempel>-<version>/`:

| Datei | Inhalt |
|---|---|
| `database.sql.gz` | Dump der Nextcloud-Datenbank |
| `files.tar.gz` | `/var/www/html` ohne `data/`: Code, `config/`, Apps, Themes (ca. 200 MB) |
| `RESTORE.txt` | die genauen Befehle, um auf genau diese Version zurückzugehen |

Die **Benutzerdateien** (`data/nc_data/data`) sind nicht enthalten. Updates verändern sie
nicht, gegen Plattenschäden braucht es trotzdem ein eigenes Backup (z. B. Snapshot der VM).
Vorher wird geprüft, ob genug Platz frei ist. Alte Backups werden nicht automatisch gelöscht;
ab vier Backups weist das Skript darauf hin. War Nextcloud schon im Wartungsmodus, bleibt es dabei.

Zurückgehen: `cat backups/<ordner>/RESTORE.txt` und die Befehle der Reihe nach ausführen.
Der Ablauf wurde mit einem Update 30 → 31 und Rückkehr auf 30 getestet.

---

## Leistung: PHP-FPM

Das offizielle Nextcloud-Image erlaubt nur **5** gleichzeitige PHP-Anfragen. Das lokale
Image setzt `pm.max_children=16` (vorsichtig gewählt, passt auch auf kleine VMs). Bei mehr RAM
in `nextcloud.env` erhöhen, danach `docker compose up -d nextcloud-fpm`:

```plaintext
PHP_FPM_MAX_CHILDREN=16         # Faustregel: für PHP verfügbarer RAM / ca. 100 MB (8 GB-Server: ~40)
PHP_FPM_START_SERVERS=4
PHP_FPM_MIN_SPARE_SERVERS=2
PHP_FPM_MAX_SPARE_SERVERS=8
PHP_FPM_MAX_REQUESTS=500
```

Ungültige Kombinationen (z. B. `MAX_SPARE` größer als `MAX_CHILDREN`) werden beim Start
automatisch korrigiert, die Korrektur steht in `docker logs nextcloud-fpm` (`fpm-pool-env: ...`).

Caches: Das offizielle Image nutzt bereits OPcache mit JIT, APCu als lokalen Cache und
Redis für verteilten Cache und Dateisperren (über `REDIS_HOST`). Das lokale Image vergrößert
nur die Speicher:

```plaintext
PHP_OPCACHE_MEMORY_CONSUMPTION=256   # Standard des Basis-Images: 128
PHP_APCU_SHM_SIZE=128M               # Standard: 32M
```

Healthchecks: `nextcloud-fpm` fragt php-fpm direkt ab (`/fpm-ping`), `nextcloud-nginx`
prüft sich selbst über `http://127.0.0.1/nginx-health`. Der Zustand steht in
`docker compose ps` (`healthy`/`unhealthy`). Während eines Updates zeigt `nextcloud-fpm`
bis zu 15 Minuten „starting“, weil erst Code kopiert und die Datenbank migriert wird.
nginx wartet bewusst nicht auf `healthy`, sonst würde `docker compose up -d` während
langer Updates hängen bleiben.

---

## Zertifikat zwischen Reverse-Proxy und nginx

Der nginx-Container erzeugt beim Start ein selbstsigniertes Zertifikat
(CN = erste Domain aus `NEXTCLOUD_TRUSTED_DOMAINS`). Im Image und im Repo liegt kein
privater Schlüssel mehr. Das Zertifikat ändert sich bei jedem Neuerstellen des Containers.
Der Reverse-Proxy darf es also nicht fest hinterlegt haben (Prüfung des Backend-Zertifikats
aus oder ein eigenes Zertifikat). Für ein eigenes Zertifikat beide Dateien mounten, z. B. in
`docker-compose.override.yml`:

```yaml
services:
  nextcloud-nginx:
    volumes:
      - ./certs/cert.pem:/etc/ssl/certs/nextcloud.local.crt:ro
      - ./certs/key.pem:/etc/ssl/private/nextcloud.local.key:ro
```

nginx spricht HTTP/2 und löst `nextcloud-fpm` zur Laufzeit über den Docker-DNS auf (ein neu
erstellter fpm-Container mit neuer IP führt also nicht mehr zu 502). Das Image wird bei jedem Push auf `main` als `latest` und
`sha-<commit>` veröffentlicht; für einen Rollback in `docker-compose.yml` den
`sha-`-Tag eintragen.

---

## OnlyOffice Document Server Integration

### Configuration

1. **Edit your environment file**
   ```bash
   nano nextcloud.env
   ```

2. **Add OnlyOffice configuration**
   ```bash
   # OnlyOffice Document Server Configuration
   ONLYOFFICE_SERVER_URL=https://office.your-domain.com
   ONLYOFFICE_JWT_SECRET=YourJWTSecretHere
   ```

### Setup OnlyOffice Connection

#### Manual Setup
```bash
./onlyoffice_connect.sh
```

#### Automated Monitoring (Recommended)
```bash
./setup_onlyoffice_cron.sh
```

Choose your preferred monitoring frequency:
- **Every minute** - For production systems with frequent connection issues
- **Every 2 minutes** - Recommended for critical systems
- **Every 5 minutes** - Recommended for normal usage
- **Every 15 minutes** - For stable systems

### Viewing Logs
```bash
tail -f logs/onlyoffice_cron.log
```

---

## Nextcloud Talk High Performance Backend (Optional)

Das Talk High Performance Backend (HPB) verbessert die Video-/Audio-Qualität bei Gruppen-Calls erheblich. Es ist optional und kann jederzeit nachinstalliert werden.

### Voraussetzungen

- Port **3478 TCP+UDP** muss in der Firewall offen sein
- Bei NAT: Port-Forwarding für 3478 erforderlich
- Nextcloud muss bereits laufen

### Einrichtung

Nextcloud muss installiert sein und laufen (siehe [Installing Nextcloud](#installing-nextcloud)).

```bash
cd /srv/docker/nextcloud
./configure_talk_hpb.sh
```

Das Skript legt `talk-hpb.env` an (Domain aus `nextcloud.env`, Secrets werden erzeugt),
startet HPB und nginx mit `docker-compose.talk-hpb.yml` und trägt Signaling, STUN und TURN
in Nextcloud ein. Es kann gefahrlos mehrfach ausgeführt werden.

Ab dann immer beide Dateien angeben (`nextcloud-cli.py` macht das automatisch, sobald
`talk-hpb.env` existiert):

```bash
docker compose -f docker-compose.yml -f docker-compose.talk-hpb.yml up -d
```

Die nginx-Location für das Signaling liegt in `nextcloud-nginx/talk-hpb.conf` und wird nach
`/etc/nginx/nextcloud.d/` gemountet. `nginx.conf` wird nicht mehr verändert, `git pull` bleibt
also konfliktfrei. Läuft der HPB-Container nicht, startet nginx trotzdem (nur Talk-Signaling
antwortet dann mit 502).

### Talk HPB Konfiguration anpassen

Die Konfiguration liegt in `talk-hpb.env`:

```bash
# Domain (muss mit NEXTCLOUD_TRUSTED_DOMAINS übereinstimmen)
NC_DOMAIN=cloud.example.com

# Timezone
TZ=Europe/Berlin

# Secrets (automatisch generiert)
TURN_SECRET=...
SIGNALING_SECRET=...
INTERNAL_SECRET=...
```

### HPB Status prüfen

```bash
# Container-Status
docker compose -f docker-compose.yml -f docker-compose.talk-hpb.yml ps

# HPB Logs
docker logs nextcloud-talk-hpb

# Nextcloud Talk-Einstellungen prüfen
docker exec --user www-data nextcloud-fpm php occ talk:signaling:list
```

### Recording Backend (Optional)

Für Call-Aufnahmen kann das Recording-Backend aktiviert werden:

```bash
# Mit Recording starten
docker compose -f docker-compose.yml -f docker-compose.talk-hpb.yml --profile recording up -d

# Recording-Location in nextcloud-nginx/talk-hpb.conf einkommentieren, nginx neu erstellen
# und das Recording-Backend in Nextcloud unter Verwaltung → Talk eintragen
```

### HPB deaktivieren

```bash
# Nur Basis-Nextcloud starten (ohne HPB)
docker compose up -d

# HPB-Container entfernen
docker rm -f nextcloud-talk-hpb

# Wichtig: talk-hpb.env umbenennen, sonst bindet nextcloud-cli.py beim
# nächsten Update docker-compose.talk-hpb.yml wieder ein
mv talk-hpb.env talk-hpb.env.disabled
```

---
