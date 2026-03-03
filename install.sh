#!/bin/bash
# ═══════════════════════════════════════════════
#  ZeNis — Install Script
#  Raspberry Pi Zero 2W · Pi OS Lite (Bookworm)
#  Rulează: sudo bash install.sh
# ═══════════════════════════════════════════════

set -e  # opreste la prima eroare

# Culori
GRN='\033[0;32m'; YLW='\033[1;33m'; RED='\033[0;31m'; BLD='\033[1m'; RST='\033[0m'
ok()   { echo -e "${GRN}[OK]${RST} $1"; }
info() { echo -e "${YLW}[..] $1${RST}"; }
err()  { echo -e "${RED}[ERR] $1${RST}"; exit 1; }
sep()  { echo -e "\n${BLD}━━━ $1 ━━━${RST}"; }

# ── Root check ────────────────────────────────
[ "$EUID" -ne 0 ] && err "Rulează cu sudo: sudo bash install.sh"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INSTALL_DIR="/opt/zenis"

# Detectăm userul real (nu root)
if [ -n "$SUDO_USER" ]; then
    REAL_USER="$SUDO_USER"
else
    REAL_USER="pi"
fi

echo ""
echo -e "${BLD}  ZeNis — Instalare pe Raspberry Pi Zero 2W${RST}"
echo -e "  Director instalare: ${INSTALL_DIR}"
echo -e "  User: ${REAL_USER}"
echo ""

# ════════════════════════════════════════════════
sep "1. Pachete sistem"
# ════════════════════════════════════════════════
info "apt-get update..."
apt-get update -qq 2>/dev/null || err "apt-get update a eșuat. Verifică conexiunea la internet."

info "Instalare pachete necesare..."
apt-get install -y \
    python3 \
    python3-pip \
    python3-venv \
    nodejs \
    npm \
    hostapd \
    dnsmasq \
    wireless-tools \
    iw \
    avahi-daemon \
    avahi-utils \
    2>/dev/null || err "Instalare pachete eșuată"

ok "Pachete instalate"

# Activare avahi (pentru zenis.local)
systemctl enable avahi-daemon 2>/dev/null || true
systemctl start  avahi-daemon 2>/dev/null || true
ok "avahi-daemon activ (zenis.local va funcționa)"

# RPi.GPIO — opțional, doar dacă suntem pe Pi real
python3 -c "import RPi.GPIO" 2>/dev/null || {
    info "Instalare RPi.GPIO..."
    apt-get install -y python3-rpi.gpio 2>/dev/null || \
    pip3 install RPi.GPIO --break-system-packages 2>/dev/null || \
    info "RPi.GPIO indisponibil — butonul GPIO nu va funcționa (OK pentru testare)"
}

# ════════════════════════════════════════════════
sep "2. Directoare"
# ════════════════════════════════════════════════
mkdir -p "${INSTALL_DIR}"/{backend,frontend,wifi_manager/templates,patterns,logs}
mkdir -p /etc/zenis
ok "Directoare create în ${INSTALL_DIR}"

# ════════════════════════════════════════════════
sep "3. WiFi Manager"
# ════════════════════════════════════════════════
cp "${SCRIPT_DIR}/wifi_manager/wifi_manager.py"            "${INSTALL_DIR}/wifi_manager/"
cp "${SCRIPT_DIR}/wifi_manager/templates/setup.html"       "${INSTALL_DIR}/wifi_manager/templates/"
chmod +x "${INSTALL_DIR}/wifi_manager/wifi_manager.py"

# Dezactivăm hostapd/dnsmasq global (wifi_manager le controlează el)
systemctl stop    hostapd 2>/dev/null || true
systemctl stop    dnsmasq 2>/dev/null || true
systemctl disable hostapd 2>/dev/null || true
systemctl disable dnsmasq 2>/dev/null || true
ok "WiFi Manager instalat"

# ════════════════════════════════════════════════
sep "4. Backend Python (FastAPI)"
# ════════════════════════════════════════════════
cp "${SCRIPT_DIR}/backend/main.py"           "${INSTALL_DIR}/backend/"
cp "${SCRIPT_DIR}/backend/requirements.txt"  "${INSTALL_DIR}/backend/"

info "Creare Python virtualenv..."
python3 -m venv "${INSTALL_DIR}/venv" || err "Nu pot crea virtualenv"
ok "Virtualenv creat"

info "pip install (poate dura 2-3 min pe Pi Zero)..."
"${INSTALL_DIR}/venv/bin/pip" install --upgrade pip --quiet
"${INSTALL_DIR}/venv/bin/pip" install \
    -r "${INSTALL_DIR}/backend/requirements.txt" \
    --quiet \
    || err "pip install a eșuat"
ok "FastAPI + uvicorn + pyserial instalate"

# ════════════════════════════════════════════════
sep "5. Frontend React (build)"
# ════════════════════════════════════════════════
info "Copiere surse frontend..."
cp -r "${SCRIPT_DIR}/frontend/." "${INSTALL_DIR}/frontend/"

# Verificăm versiunea Node — Pi OS Lite Bookworm vine cu Node 18+
NODE_VER=$(node --version 2>/dev/null | cut -d'.' -f1 | tr -d 'v' || echo "0")
if [ "$NODE_VER" -lt 16 ]; then
    info "Node.js $NODE_VER e prea vechi. Instalăm Node 20 LTS..."
    curl -fsSL https://deb.nodesource.com/setup_20.x | bash - 2>/dev/null
    apt-get install -y nodejs 2>/dev/null
    ok "Node.js $(node --version) instalat"
else
    ok "Node.js $(node --version) OK"
fi

info "npm install (poate dura 5-10 min pe Pi Zero — te rog fii răbdător)..."
cd "${INSTALL_DIR}/frontend"
npm install --prefer-offline --no-audit --no-fund 2>/dev/null \
    || npm install --no-audit --no-fund \
    || err "npm install a eșuat"
ok "Dependențe npm instalate"

info "React build (poate dura 3-5 min pe Pi Zero)..."
GENERATE_SOURCEMAP=false npm run build 2>/dev/null \
    || err "npm run build a eșuat. Rulează manual: cd /opt/zenis/frontend && npm run build"
ok "Frontend build-uit în ${INSTALL_DIR}/frontend/build"

cd "${SCRIPT_DIR}"

# ════════════════════════════════════════════════
sep "6. Systemd services"
# ════════════════════════════════════════════════
# Înlocuim __USER__ cu userul real
sed "s/__USER__/${REAL_USER}/g" \
    "${SCRIPT_DIR}/systemd/zenis.service" \
    > /etc/systemd/system/zenis.service

cp "${SCRIPT_DIR}/systemd/zenis-wifi.service" \
   /etc/systemd/system/zenis-wifi.service

systemctl daemon-reload
systemctl enable zenis-wifi.service
systemctl enable zenis.service
ok "Services activate"

# ════════════════════════════════════════════════
sep "7. Permisiuni"
# ════════════════════════════════════════════════
chown -R "${REAL_USER}:${REAL_USER}" "${INSTALL_DIR}"
# Wifi manager trebuie root — nu schimbăm owner
chmod +x "${INSTALL_DIR}/wifi_manager/wifi_manager.py"

# Serial access
usermod -aG dialout "${REAL_USER}" 2>/dev/null || true
ok "Permisiuni setate (user ${REAL_USER} în grupul dialout)"

# ════════════════════════════════════════════════
# DONE
# ════════════════════════════════════════════════
echo ""
echo -e "${GRN}${BLD}════════════════════════════════════════${RST}"
echo -e "${GRN}${BLD}  ✓  Instalare completă!${RST}"
echo -e "${GRN}${BLD}════════════════════════════════════════${RST}"
echo ""
echo -e "${BLD}Ce se întâmplă la reboot:${RST}"
echo "  1. zenis-wifi pornește și verifică WiFi"
echo "     Dacă nu e configurat WiFi → AP 'ZeNis-Setup' (parolă: zenis1234)"
echo "     Conectează telefonul → http://192.168.4.1 → alege WiFi-ul tău"
echo "  2. zenis pornește FastAPI pe port 8000"
echo ""
echo -e "${BLD}Acces după reboot:${RST}"
echo "  http://zenis.local"
echo ""
echo -e "${BLD}Comenzi utile:${RST}"
echo "  sudo systemctl status zenis          # status"
echo "  sudo journalctl -u zenis -f          # logs live"
echo "  sudo journalctl -u zenis-wifi -f     # logs wifi"
echo "  curl http://localhost:8000/api/status # test API"
echo "  sudo rm /etc/zenis/wifi.json && sudo reboot  # reset WiFi"
echo ""

read -rp "Repornești acum? [y/N] " yn
if [[ "$yn" =~ ^[Yy]$ ]]; then
    echo "Repornire în 3 secunde..."
    sleep 3
    reboot
fi
