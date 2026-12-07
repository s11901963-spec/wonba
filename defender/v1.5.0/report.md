# Defender check: v1.5.0

Machine: Microsoft Windows Server 2025 Datacenter 10.0.26100 (GitHub-hosted runner)
Defender: engine 1.1.26100.4, platform 4.18.26100.4, signatures 1.463.651.0 (12/07/2026 08:01:41); real-time False, behavior False, cloud lookups 2, samples 2 (2 = never send)

**Verdict: clean**

## Scans
- downloaded file: `WONBA-Windows-x64-Setup.exe` exit 0, 0.1s, threats: none
- downloaded file: `WONBA-Windows-x64.zip` exit 0, 8.9s, threats: none
- portable folder (unzipped): `wonba-portable` exit 0, 2.2s, threats: none
- installed folder: `WONBA` exit 0, 2.3s, threats: none

## Detections recorded by Defender
- none

## Files
- WONBA-Windows-x64-Setup.exe: 55487170 bytes, sha256 027750eefbbb7d1e918bd97ad4f8cb6a4c3794d040e43914e432ea5593a74d9a, signature NotSigned, company 'WONBA                                                       ', product 'WONBA                                                       ', version '                    '
- WONBA-Windows-x64.zip: 79077101 bytes, sha256 619481c2588f1f538fc1520d6def0a50b6c66e78a48306c76cabf8b1ef89e887, signature UnknownError, company '', product '', version ''
- WONBA.exe: 11237383 bytes, sha256 f2584f89ff4e1b7de445740f93f1077d96b66cc46fd10317efd411ee1ac575d1, signature NotSigned, company '', product '', version ''

## Install / run / uninstall
- install: exit 0, installed True, 325 files, start menu True, autostart entries: 0
- run: answered True
- uninstall: exit 0, app removed True, files left 0, start menu left False
