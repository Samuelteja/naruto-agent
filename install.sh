#!/bin/bash

# Stop on any error
set -e

echo "--- Naruto Agent Installer ---"

# --- 1. Create User and Directory ---
echo "[1/6] Creating user and installation directory..."
sudo useradd --system --no-create-home naruto_user || echo "User 'naruto_user' already exists. Skipping."
INSTALL_DIR="/opt/naruto-agent"
sudo mkdir -p $INSTALL_DIR
sudo chown naruto_user:naruto_user $INSTALL_DIR

# --- 2. Copy Application Files ---
echo "[2/6] Copying application files..."
sudo cp -r ./* $INSTALL_DIR/
sudo chown -R naruto_user:naruto_user $INSTALL_DIR

# --- 3. Set up Python Virtual Environment ---
echo "[3/6] Setting up Python virtual environment..."
cd $INSTALL_DIR
sudo -u naruto_user python3 -m venv venv
sudo -u naruto_user ./venv/bin/pip install -r requirements.txt

# --- 4. Configure the Agent ---
echo "[4/6] Creating configuration file..."
sudo cp .env $INSTALL_DIR/config.env
sudo chown naruto_user:naruto_user $INSTALL_DIR/config.env
echo "IMPORTANT: Please edit the configuration file at $INSTALL_DIR/config.env with your credentials."
read -p "Press [Enter] key to continue after editing..."

# --- 5. Install Systemd Services ---
echo "[5/6] Installing systemd service and timer..."
sudo cp $INSTALL_DIR/naruto.service /etc/systemd/system/
sudo cp $INSTALL_DIR/naruto.timer /etc/systemd/system/
sudo systemctl daemon-reload

# --- 6. Enable and Start the Timer ---
echo "[6/6] Enabling and starting the timer..."
sudo systemctl enable naruto.timer
sudo systemctl start naruto.timer

echo "--- Installation Complete! ---"
echo "The Naruto agent will now run every 15 minutes."
echo "To check the status of the timer, run: systemctl status naruto.timer"
echo "To see the logs from the agent, run: journalctl -u naruto.service -f"