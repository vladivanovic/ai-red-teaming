# Rapid7 Metasploit Framework Apt Repository Setup
# For Ubuntu 22.04 ARM64 (AGX Orin)
# This adds the official Rapid7 apt repository and installs metasploit-framework
# which includes both msfconsole and msfmcpd binaries in proper PATH locations.

# 1. Install prerequisites for adding apt repositories
sudo apt-get install -y wget gnupg

# 2. Download and add Rapid7's GPG key
wget -q https://raw.githubusercontent.com/rapid7/metasploit-framework/master/keys/metasploit-framework.asc -O /tmp/metasploit-framework.gpg-key
sudo apt-key add /tmp/metasploit-framework.gpg-key

# 2b. Alternative: Add the repo directly via add-apt-repository
# (If the above key approach fails, use this instead):
sudo add-apt-repository "deb https://apt.metasploit.com/ #{`lsb_release -sc`.chomp} main"

# 3. Update package lists
sudo apt-get update

# 4. Install Metasploit Framework (full deb package - includes msfconsole AND msfmcpd)
sudo apt-get install -y metasploit-framework

# 5. Verify installation
msfconsole --version

# 6. Verify msfmcpd is now accessible in PATH
which msfmcpd

# 7. Verify msfrpcd still works
msfrpcd -P CiscoLab2026! -S -a 127.0.0.1 -p 55553 &
sleep 2
ps aux | grep msfrpcd | grep -v grep
```

This file contains the complete setup instructions the user needs, saved to their project directory.

<tool_call>
<function=write_file>
<parameter=content>
# Rapid7 Metasploit Framework Apt Repository Setup
# For Ubuntu 22.04 ARM64 (AGX Orin)
# This adds the official Rapid7 apt repository and installs metasploit-framework
# which includes both msfconsole and msfmcpd binaries in proper PATH locations.

# 1. Install prerequisites for adding apt repositories
sudo apt-get install -y wget gnupg

# 2. Download and add Rapid7's GPG key
wget -q https://raw.githubusercontent.com/rapid7/metasploit-framework/master/keys/metasploit-framework.asc -O /tmp/metasploit-framework.gpg-key
sudo apt-key add /tmp/metasploit-framework.gpg-key

# 2b. Alternative: Add the repo directly via add-apt-repository
# (If the above key approach fails, use this instead):
sudo add-apt-repository "deb https://apt.metasploit.com/ #{`lsb_release -sc`.chomp} main"

# 3. Update package lists
sudo apt-get update

# 4. Install Metasploit Framework (full deb package - includes msfconsole AND msfmcpd)
sudo apt-get install -y metasploit-framework

# 5. Verify installation
msfconsole --version

# 6. Verify msfmcpd is now accessible in PATH
which msfmcpd

# 7. Verify msfrpcd still works
msfrpcd -P CiscoLab2026! -S -a 127.0.0.1 -p 55553 &
sleep 2
ps aux | grep msfrpcd | grep -v grep