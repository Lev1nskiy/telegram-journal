#!/usr/bin/env bash
# Независимую проверенную копию установить вне релиза; запуск только владельцем.
set -Eeuo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
unset PYTHONPATH PYTHONHOME BASH_ENV ENV CDPATH
(( EUID == 0 )) || { echo 'Требуется администратор VPS.' >&2; exit 1; }
stage=${1:?Защищённый stage}
bundle=${2:?Каталог пакета с source.zip, evidence.json и reports}
commit=${3:?Точный SHA}
recipient=${4:?Публичный age recipient}
[[ $# == 4 && $commit =~ ^[0-9a-f]{40}$ && $recipient == age1* ]]
verifier=/usr/local/lib/telegram-journal/verify_local_release.py
# До выполнения release-кода: root trust, exact SHA, package и QA.
/usr/bin/python3 -I "$verifier" --stage "$stage" --archive "$bundle/source.zip" --evidence "$bundle/evidence.json" --reports "$bundle/reports" --commit "$commit"
exec /bin/bash "$stage/ops/install_candidate.sh" "$recipient" "$commit" --local-evidence "$bundle"
