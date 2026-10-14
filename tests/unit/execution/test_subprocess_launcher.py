from pathlib import Path
import runpy
from types import SimpleNamespace
import pytest
from llm_materials.execution.models import ExecutionProfile, profile_config_hash
from llm_materials.execution import dispatcher as dp
from llm_materials.execution.environment_cache import resolve_md_environment_check

PROGRAM=Path(__file__).resolve().parents[3]
fixtures=runpy.run_path(str(PROGRAM/'tests/unit/execution/test_environment_cache.py'))

def build(**changes):
    raw=fixtures['profile']().model_dump(mode='json')
    for key in ['container_launcher','lammps_executable','approved_remote_root']:
        if raw.get(key) is None:raw.pop(key,None)
    raw.update(changes)
    raw['config_hash']=profile_config_hash(raw)
    return ExecutionProfile.model_validate(raw)

LAUNCHER={'environment_script':'/site/env.sh','image_env_var':'SIF','mpi_type':'pmix_v3',
          'runtime':'singularity','binds':[], 'container_environment_script':'/opt/env.sh'}

def test_profile_label_is_not_a_software_identity():
    old=fixtures['profile'](); observed=fixtures['runtime'](old)
    renamed=build(profile_id='new-research-project')
    result=resolve_md_environment_check(renamed,observed,(fixtures['receipt'](old,observed),),
        resources=fixtures['resources'](),evidence_resolver=lambda _:True)
    assert result.status=='reusable'
    other=build(profile_id='new-research-project',cluster_id='other-cluster')
    result=resolve_md_environment_check(other,observed,(fixtures['receipt'](old,observed),),
        resources=fixtures['resources'](),evidence_resolver=lambda _:True)
    assert result.status!='reusable'

def test_subprocess_mode_keeps_host_driver_and_renders_single_launcher():
    p=build(container_launcher=LAUNCHER,lammps_executable='lmp_mpi',
            container_subprocess_wrapper='llm-mc-lammps.sh')
    obj=SimpleNamespace(profile=p)
    assert dp.DPDispatcherAdapter._render_task_command(obj,'bash run_ti.sh')=='bash run_ti.sh'
    wrapper=dp.render_lammps_subprocess_wrapper(p)
    assert wrapper.count('srun')==1
    assert 'source /site/env.sh' in wrapper
    assert 'lmp_mpi "$@"' in wrapper
    assert '--mpi=pmix_v3' in wrapper

@pytest.mark.parametrize('path',['../escape.sh','/absolute.sh'])
def test_subprocess_wrapper_path_is_bounded(path):
    with pytest.raises(ValueError):
        build(container_launcher=LAUNCHER,lammps_executable='lmp_mpi',container_subprocess_wrapper=path)

def test_subprocess_requires_declared_container_and_binary():
    with pytest.raises(ValueError):build(container_subprocess_wrapper='lmp.sh')

def test_modified_or_missing_forwarded_wrapper_is_rejected(tmp_path):
    p=build(container_launcher=LAUNCHER,lammps_executable='lmp_mpi',
            container_subprocess_wrapper='lmp.sh')
    wrapper=dp.render_lammps_subprocess_wrapper(p)
    (tmp_path/'lmp.sh').write_bytes(wrapper.encode('utf-8'))
    dp.validate_lammps_subprocess_wrapper(p,tmp_path,['lmp.sh'])
    with pytest.raises(dp.PreparationError):dp.validate_lammps_subprocess_wrapper(p,tmp_path,[])
    (tmp_path/'lmp.sh').write_text('#!/bin/bash\nother_lmp\n',encoding='utf-8')
    with pytest.raises(dp.PreparationError):dp.validate_lammps_subprocess_wrapper(p,tmp_path,['lmp.sh'])

