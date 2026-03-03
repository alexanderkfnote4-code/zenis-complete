#!/bin/bash
# ═══════════════════════════════════════════════════
#  ZeNis — Install Script (fără npm build!)
#  Raspberry Pi Zero 2W · Pi OS Lite (Bookworm)
#  Rulează: sudo bash install.sh
# ═══════════════════════════════════════════════════
set -e

GRN='\033[0;32m'; YLW='\033[1;33m'; RED='\033[0;31m'; BLD='\033[1m'; RST='\033[0m'
ok()   { echo -e "${GRN}[OK]${RST} $1"; }
info() { echo -e "${YLW}[..]${RST} $1"; }
err()  { echo -e "${RED}[ERR]${RST} $1"; exit 1; }
sep()  { echo -e "\n${BLD}━━━ $1 ━━━${RST}"; }

[ "$EUID" -ne 0 ] && err "Rulează cu: sudo bash install.sh"

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEST="/opt/zenis"
USER="${SUDO_USER:-pi}"

echo ""
echo -e "${BLD}  ZeNis Sand Table — Instalare${RST}"
echo -e "  User: ${USER} | Dest: ${DEST}"
echo ""

# ════════════════════════════════════════════════
sep "1. Pachete sistem (fără nodejs!)"
# ════════════════════════════════════════════════
info "apt-get update..."
apt-get update -qq 2>/dev/null || err "Fără internet. Conectează Pi-ul la WiFi."

info "Instalare pachete..."
apt-get install -y -qq \
    python3 python3-pip python3-venv \
    hostapd dnsmasq \
    wireless-tools iw \
    avahi-daemon \
    2>/dev/null || err "apt-get install a eșuat"
ok "Pachete instalate (NO nodejs necesar)"

systemctl enable avahi-daemon 2>/dev/null || true
systemctl start  avahi-daemon 2>/dev/null || true
ok "avahi activ → zenis.local va funcționa"

# RPi.GPIO pentru buton fizic
apt-get install -y -qq python3-rpi.gpio 2>/dev/null || \
    pip3 install RPi.GPIO --break-system-packages -q 2>/dev/null || \
    info "RPi.GPIO indisponibil — butonul GPIO nu va funcționa (OK pentru test)"

# ════════════════════════════════════════════════
sep "2. Directoare"
# ════════════════════════════════════════════════
mkdir -p "${DEST}"/{backend,static,wifi_manager/templates,patterns,logs}
mkdir -p /etc/zenis
ok "Directoare create în ${DEST}"

# ════════════════════════════════════════════════
sep "3. Frontend (HTML standalone — fără build!)"
# ════════════════════════════════════════════════
cp "${DIR}/static/index.html" "${DEST}/static/"
ok "Frontend copiat (un singur fișier HTML, rulează direct în browser)"

# ════════════════════════════════════════════════
sep "4. Backend Python (FastAPI)"
# ════════════════════════════════════════════════
cp "${DIR}/backend/main.py"          "${DEST}/backend/"
cp "${DIR}/backend/requirements.txt" "${DEST}/backend/"

info "Creare Python virtualenv..."
python3 -m venv "${DEST}/venv" || err "Nu pot crea virtualenv"

info "pip install FastAPI + uvicorn + pyserial (2-3 min)..."
"${DEST}/venv/bin/pip" install --upgrade pip -q
"${DEST}/venv/bin/pip" install \
    -r "${DEST}/backend/requirements.txt" \
    -q || err "pip install a eșuat"
ok "Backend Python instalat"

# ════════════════════════════════════════════════
sep "5. WiFi Manager"
# ════════════════════════════════════════════════
cp "${DIR}/wifi_manager/wifi_manager.py"          "${DEST}/wifi_manager/"
cp "${DIR}/wifi_manager/templates/setup.html"     "${DEST}/wifi_manager/templates/"
chmod +x "${DEST}/wifi_manager/wifi_manager.py"

systemctl stop    hostapd dnsmasq 2>/dev/null || true
systemctl disable hostapd dnsmasq 2>/dev/null || true
ok "WiFi Manager instalat"

# ════════════════════════════════════════════════
sep "6. Systemd services"
# ════════════════════════════════════════════════
# zenis.service
cat > /etc/systemd/system/zenis.service << SVCEOF
[Unit]
Description=ZeNis Backend
After=network.target zenis-wifi.service
Wants=network.target

[Service]
Type=simple
User=${USER}
WorkingDirectory=${DEST}/backend
ExecStart=${DEST}/venv/bin/uvicorn main:app --host 0.0.0.0 --port 8000 --workers 1
Restart=on-failure
RestartSec=10
Environment=PYTHONUNBUFFERED=1
Environment=ZENIS_PATTERNS=${DEST}/patterns

[Install]
WantedBy=multi-user.target
SVCEOF

# zenis-wifi.service
cat > /etc/systemd/system/zenis-wifi.service << SVCEOF
[Unit]
Description=ZeNis WiFi Manager
Before=zenis.service
After=network-pre.target

[Service]
Type=simple
User=root
ExecStart=/usr/bin/python3 ${DEST}/wifi_manager/wifi_manager.py
Restart=on-failure
RestartSec=5
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
SVCEOF

systemctl daemon-reload
systemctl enable zenis-wifi.service zenis.service
ok "Services activate"

# ════════════════════════════════════════════════
sep "7. Permisiuni"
# ════════════════════════════════════════════════
chown -R "${USER}:${USER}" "${DEST}"
usermod -aG dialout "${USER}" 2>/dev/null || true
ok "Permisiuni OK (${USER} în grupul dialout pentru serial)"

# ════════════════════════════════════════════════
echo ""
echo -e "${GRN}${BLD}════════════════════════════════════${RST}"
echo -e "${GRN}${BLD}  ✓  Instalare completă!${RST}"
echo -e "${GRN}${BLD}════════════════════════════════════${RST}"
echo ""
echo -e "  Accesează: ${BLD}http://zenis.local${RST}"
echo ""
echo -e "  Prima pornire fără WiFi configurat:"
echo -e "  → WiFi: ${BLD}ZeNis-Setup${RST}  Parolă: ${BLD}zenis1234${RST}"
echo -e "  → Browser: ${BLD}http://192.168.4.1${RST}"
echo ""
echo -e "  Comenzi utile:"
echo -e "  ${YLW}sudo systemctl status zenis${RST}"
echo -e "  ${YLW}sudo journalctl -u zenis -f${RST}"
echo -e "  ${YLW}curl http://localhost:8000/api/status${RST}"
echo ""

read -rp "Repornești acum? [y/N] " yn
[[ "$yn" =~ ^[Yy]$ ]] && { echo "Reboot în 3s..."; sleep 3; reboot; }
