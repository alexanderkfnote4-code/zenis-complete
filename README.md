# ZeNis — Instalare pe Raspberry Pi Zero 2W

## Conținut pachet

```
zenis-complete/
├── backend/
│   ├── main.py              ← FastAPI (API + Serial + WebSocket)
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── index.js
│   │   └── ZeNisEditor.jsx  ← Editorul de pattern-uri
│   ├── public/index.html
│   ├── package.json
│   └── .env
├── wifi_manager/
│   ├── wifi_manager.py      ← AP setup + buton GPIO3
│   └── templates/setup.html
├── systemd/
│   ├── zenis.service
│   └── zenis-wifi.service
├── install.sh               ← Rulezi DOAR asta
└── README.md
```

---

## Instalare — Pas cu Pas

### Pasul 1: Copiază pe Pi

**De pe calculatorul tău (Windows/Mac/Linux):**

```bash
scp -r zenis-complete/ pi@zenis.local:~
```

Dacă nu merge cu `zenis.local`, folosește IP-ul direct:
```bash
# Află IP-ul Pi-ului (din router sau: ping raspberrypi.local)
scp -r zenis-complete/ pi@192.168.1.XX:~
```

### Pasul 2: SSH pe Pi

```bash
ssh pi@zenis.local
# sau
ssh pi@192.168.1.XX
```

### Pasul 3: Instalează

```bash
cd ~/zenis-complete
sudo bash install.sh
```

> ⏳ **Durată:** ~15-20 minute pe Pi Zero 2W (npm e lent pe ARM)
> Nu închide terminalul! Lasă-l să ruleze.

### Pasul 4: Reboot

La final scriptul te întreabă dacă repornești. Spune **Y**.

```bash
sudo reboot
```

### Pasul 5: Accesează

Deschide browserul pe telefon/calculator conectat la același WiFi:
```
http://zenis.local
```

---

## Prima pornire — fără WiFi configurat

Dacă Pi-ul nu s-a mai conectat la WiFi:

1. Pe telefonul tău → **WiFi** → caută **ZeNis-Setup**
2. Conectează-te cu parola: **zenis1234**
3. Browserul deschide automat pagina de configurare
   (sau mergi manual la **http://192.168.4.1**)
4. Alege rețeaua WiFi → introdu parola → Conectează
5. Pi-ul se repornește, conectează-te înapoi la WiFi-ul tău normal
6. Deschide **http://zenis.local**

---

## Conectare Arduino

Arduino Uno conectat prin USB la Pi Zero 2W.

**Detectare port:**
```bash
ls /dev/ttyUSB* /dev/ttyACM*
```

De obicei este `/dev/ttyUSB0` sau `/dev/ttyACM0`.

Dacă e pe `ttyACM0`, schimbă în service:
```bash
sudo nano /etc/systemd/system/zenis.service
# Adaugă pe linia Environment:
Environment=ZENIS_SERIAL=/dev/ttyACM0

sudo systemctl daemon-reload
sudo systemctl restart zenis
```

---

## Depanare

### Frontend nu apare (pagina goală sau 404)

```bash
# Verifică dacă build-ul există
ls /opt/zenis/frontend/build/

# Dacă nu există, fă build manual:
cd /opt/zenis/frontend
npm run build

# Restart backend
sudo systemctl restart zenis
```

### Backend nu pornește

```bash
sudo journalctl -u zenis -f
```

Erori comune:
- `ModuleNotFoundError` → `cd /opt/zenis && venv/bin/pip install -r backend/requirements.txt`
- `Address already in use` → `sudo fuser -k 8000/tcp`

### WiFi Manager nu pornește

```bash
sudo journalctl -u zenis-wifi -f
```

### Testare API fără browser

```bash
curl http://localhost:8000/api/status
curl http://localhost:8000/api/patterns
```

### Reset WiFi complet

```bash
sudo rm /etc/zenis/wifi.json
sudo reboot
```

### Buton GPIO nu funcționează

```bash
# Verifică că RPi.GPIO e instalat
python3 -c "import RPi.GPIO; print('OK')"

# Dacă nu:
sudo apt-get install python3-rpi.gpio
```

---

## API Endpoints

| Method | URL | Descriere |
|--------|-----|-----------|
| GET | `/api/status` | Status general |
| GET | `/api/patterns` | Lista pattern-uri |
| POST | `/api/patterns/save` | Salvează pattern |
| DELETE | `/api/patterns/{id}` | Șterge pattern |
| POST | `/api/play/{id}?speed=50` | Execută pe masă |
| POST | `/api/stop` | Oprește |
| POST | `/api/pause` | Pauză |
| POST | `/api/resume` | Continuă |
| POST | `/api/speed` | `{"speed": 50}` |
| GET | `/api/serial/ports` | Porturi disponibile |
| POST | `/api/serial/connect` | `{"port": "/dev/ttyUSB0"}` |
| WS | `/ws` | Status live |
| GET | `/docs` | Swagger UI |

---

## Structură pe Pi după instalare

```
/opt/zenis/
├── backend/
│   └── main.py
├── frontend/
│   └── build/          ← servit de FastAPI
├── wifi_manager/
│   └── wifi_manager.py
├── patterns/           ← fișierele .thr salvate
├── venv/               ← Python virtualenv
└── logs/

/etc/zenis/
└── wifi.json           ← șterge pentru reset WiFi

/etc/systemd/system/
├── zenis.service
└── zenis-wifi.service
```

---

## Comenzi rapide

```bash
# Status
sudo systemctl status zenis
sudo systemctl status zenis-wifi

# Logs live
sudo journalctl -u zenis -f
sudo journalctl -u zenis-wifi -f

# Restart
sudo systemctl restart zenis

# Test
curl http://zenis.local/api/status

# Reset WiFi
sudo rm /etc/zenis/wifi.json && sudo reboot
```
