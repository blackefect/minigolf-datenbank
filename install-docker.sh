#!/usr/bin/env bash
# Einmalig mit sudo ausführen: installiert Docker und gibt dem Benutzer Docker-Rechte.
set -euo pipefail
apt-get update
apt-get install -y docker.io docker-compose-v2
usermod -aG docker "${SUDO_USER:?bitte mit sudo ausführen}"
systemctl enable --now docker
echo "Docker installiert. Benutzer $SUDO_USER ist jetzt in der Gruppe docker."
