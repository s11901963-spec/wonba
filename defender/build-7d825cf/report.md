# Defender check: build-7d825cf

Machine: Microsoft Windows Server 2025 Datacenter 10.0.26100 (GitHub-hosted runner)
Defender: engine 1.1.26100.4, platform 4.18.26100.4, signatures 1.463.651.0 (12/07/2026 08:01:41); real-time True, behavior True, cloud lookups 2, samples 2 (2 = never send)

**Verdict: clean**

## Scans
- downloaded file: `WONBA-Windows-x64-Setup.exe` exit 0, 1.5s, threats: none
- downloaded file: `WONBA-Windows-x64.zip` exit 0, 11.4s, threats: none
- portable folder (unzipped): `wonba-portable` exit 0, 5.6s, threats: none
- installed folder: `WONBA` exit 0, 5.5s, threats: none

## Detections recorded by Defender
- none

## Files
- WONBA-Windows-x64-Setup.exe: 56622946 bytes, sha256 346db0fe2bd2198c335ef2b2e9ddb768d68d96b810ca928bf482ac6f8209007b, signature NotSigned, company 'WONBA                                                       ', product 'WONBA                                                       ', version '1.5.0               '
- WONBA-Windows-x64.zip: 80532933 bytes, sha256 42e0d8df5e1f0afcc110a6134948637e690795d431a4dce9ce45801f9734568d, signature UnknownError, company '', product '', version ''
- WONBA.exe: 11315330 bytes, sha256 c411c1dc9297802a4823641552bde9f1bbe2a84d756736a3bf3079a08d70bec4, signature NotSigned, company 'WONBA', product 'WONBA', version '1.5.0'

## Install / run / uninstall
- install: exit 0, installed True, 357 files, start menu True, autostart entries: 0
- run: answered True
- uninstall: exit 0, app removed True, files left 0, start menu left False
