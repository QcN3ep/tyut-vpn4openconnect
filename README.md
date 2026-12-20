# tyut-vpn4openconnect

> 本项目与太原理工大学及 Array Networks 无关。

学校推荐的 VPN 工具非常难用，于是便有了这个项目，可以在网页登录的时候自动拉起 OpenConnect 连接 VPN。

需要 systemd 以及遵守 FHS 的 Linux 发行版（也就是不支持 Gentoo 以及 NixOS 之类）。

## 安装

1. 需要安装 OpenConnect（9.0 以上）

Debian / Ubuntu / Linux Mint

```bash
sudo apt update
sudo apt install openconnect
```

Fedora

```bash
sudo dnf install openconnect
```

RHEL / CentOS / Rocky Linux / AlmaLinux

```bash
sudo dnf install epel-release
sudo dnf install openconnect NetworkManager-openconnect
```

Arch Linux / Manjaro

```bash
sudo pacman -S openconnect networkmanager-openconnect
```

openSUSE / SLES

```bash
sudo zypper install openconnect
```

2. 安装 tyut-vpn4openconnect

```
git clone https://github.com/QcN3ep/tyut-vpn4openconnect.git
cd tyut-vpn4openconnect
sudo ./install.sh
```

3. 在浏览器中启用

需要 Tampermonkey 或 Violentmonkey

导入脚本

```text
/usr/local/share/tyut-vpn4openconnect/userscript/tyut-vpn4openconnect.user.js
```

## 卸载

```bash
sudo systemctl disable --now tyut-vpn4openconnect-helper
sudo rm -f /etc/systemd/system/tyut-vpn4openconnect-helper.service
sudo systemctl daemon-reload
sudo rm -rf /usr/local/lib/tyut-vpn4openconnect /usr/local/share/tyut-vpn4openconnect /etc/tyut-vpn4openconnect
```

## 许可证

详见 [LICENSE](LICENSE)。
