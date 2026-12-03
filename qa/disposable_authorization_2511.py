"""Root entry gate для отдельно созданной одноразовой VM, не persistent journal-ci."""
import json,os,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from ops.ci_evidence import authorize_disposable,protected

def require_disposable():
    if os.environ.get('GITHUB_ACTIONS')=='true' and os.environ.get('RUNNER_ENVIRONMENT')=='github-hosted':return 'github-hosted'
    if os.geteuid()!=0 or os.environ.get('GITHUB_ACTIONS')!='true' or os.environ.get('RUNNER_ENVIRONMENT')!='self-hosted' or os.environ.get('RUNNER_NAME')=='journal-ci':raise ValueError('DISPOSABLE_ADMIN_VM_REQUIRED')
    policy=json.loads(protected(Path('/etc/journal-ci-disposable/trust.json')))
    authorization=json.loads(protected(Path('/etc/journal-ci-disposable/permit.json')))
    binding=dict(repository='Lev1nskiy/telegram-journal',commit=os.environ['GITHUB_SHA'],run_id=int(os.environ['GITHUB_RUN_ID']))
    value=authorize_disposable(policy,authorization,binding)
    if value['machine_id']!=Path('/etc/machine-id').read_text().strip() or value['boot_id']!=Path('/proc/sys/kernel/random/boot_id').read_text().strip():raise ValueError('DISPOSABLE_VM_IDENTITY_MISMATCH')
    if value['runner_name']!=os.environ['RUNNER_NAME']:raise ValueError('DISPOSABLE_RUNNER_MISMATCH')
    return 'self-hosted-disposable'
