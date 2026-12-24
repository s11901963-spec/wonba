#!/bin/bash
# Keeps what a trial found in a branch of its own, whether it went well or not:  bash report.sh NAME
set -u
mkdir -p report
[ -d dist ] && (cd dist && sha256sum NEXORA* >../report/sums.txt; wc -c NEXORA* >../report/sizes.txt)
rm -f report/setup.log
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git checkout -q --orphan "trial-$1"
git rm -rfq --cached . >/dev/null
git add -f report
git commit -qm "Trial of ${GITHUB_SHA:0:7} on $1"
git push -fq origin "trial-$1"
