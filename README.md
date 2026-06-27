Install:
```bash
sudo apt-get update -y 2>/dev/null >/dev/null; echo -n "Installing prerequisites... "; sudo apt-get install -y python3 python3-pip bluez >/dev/null 2>&1 && echo "[DONE]" || echo "[FAILED]"; mkdir -p ~/spectre && curl -s -o ~/spectre/spectre.py https://raw.githubusercontent.com/turtle0517/spectre/refs/heads/main/spectre.py && chmod +x ~/spectre/spectre.py && touch ~/.bashrc && (grep -qF "alias spectre=" ~/.bashrc || echo "alias spectre='sudo python3 ~/spectre/spectre.py'" >> ~/.bashrc) && alias spectre='sudo python3 ~/spectre/spectre.py'
