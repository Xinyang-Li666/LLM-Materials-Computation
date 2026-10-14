"""Opt-in checks of a selected installed/source component, never an implicit snapshot."""

import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.skipif(not os.environ.get("LLM_MC_TEST_MATGEN_ROOT"),
                    reason="set LLM_MC_TEST_MATGEN_ROOT when the actual binding changes")
def test_actual_component_export_and_standard_readback(tmp_path: Path):
    root = Path(os.environ["LLM_MC_TEST_MATGEN_ROOT"]).resolve()
    repo = Path(__file__).parents[3]
    script = r'''
import hashlib, sys
from pathlib import Path
root, work, repo = map(Path, sys.argv[1:])
sys.path.insert(0, str(repo / 'packages/llm_materials/src'))
sys.path.insert(0, str(repo / 'packages/scientific_reasoning/src'))
sys.path.insert(0, str(root))
import llm_matgen
assert Path(llm_matgen.__file__).resolve().is_relative_to(root)
from pymatgen.core import Lattice, Structure
from pymatgen.io.vasp import Poscar
from llm_materials.config.models import LocalConfig
from llm_materials.config.components import (
    validate_llm_matgen_binding, assess_llm_matgen_lammps_export)
from llm_materials.matgen.adapter import MatGenAdapter
from llm_materials.matgen.models import StructureArtifact, StructureFormat, StructureRequest
config = LocalConfig()
config = config.model_copy(update={'components': config.components.model_copy(update={
    'llm_matgen': config.components.llm_matgen.model_copy(
        update={'mode': 'external', 'root': root})})})
binding = validate_llm_matgen_binding(config)
adapter = MatGenAdapter(work, external_binding=binding)
for name, lattice, element in [
    ('hex', Lattice.hexagonal(3.2, 5.2), 'Mg'),
    ('triclinic', Lattice.from_parameters(4.0, 4.3, 5.1, 78, 83, 71), 'Mg'),
    ('cubic', Lattice.cubic(3.6), 'Cu'),
]:
    source = Structure(lattice, [element, element], [[0.2,0.3,0.4], [0.7,0.8,0.9]])
    path = work / (name + '.vasp')
    Poscar(source).write_file(path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    artifact = StructureArtifact(artifact_id=digest, structure_ref=path.name,
        format='poscar', formula=element, atom_count=2, structure_hash=digest,
        parent_hashes=[], actual_parameters={}, warnings=[], manifest_ref='test',
        viewer_ref=None, metadata={})
    out = adapter.export(artifact, {StructureFormat.LAMMPS_DATA},
                         lammps_type_map={1:'Ni', 2:'Mg', 3:'Al', 4:'Cu'})[0]
    features = ('explicit_full_type_map',)
    if name == 'hex':
        features += ('triclinic_cell',)
    assert all(x.status == 'ready' for x in assess_llm_matgen_lammps_export(
        binding, required_features=features, validated_export=out))
    recovered = artifact.model_copy(update={'structure_ref':out.ref,
        'format':StructureFormat.LAMMPS_DATA, 'metadata':out.metadata})
    restored = adapter.read_structure(recovered)
    assert abs(restored.lattice.gamma - source.lattice.gamma) < 1e-7
    assert restored.species == source.species
    generated = adapter.generate(StructureRequest(
        request_id='vacancy-' + name, generator='vacancy', input_refs=[out.ref],
        parameters={'target_elements':[element], 'counts':[1], 'variants_per_count':1},
        formats={'poscar'}, seed=7, max_structures=1, max_atoms=20, viewer=False,
        lammps_type_map={1:'Ni', 2:'Mg', 3:'Al', 4:'Cu'}))
    assert len(generated) == 1
    assert abs(adapter.read_structure(generated[0]).lattice.gamma-source.lattice.gamma) < 1e-7
print('actual binding: cubic/hexagonal/triclinic, sparse occupied types, mapped readback passed')
'''
    result = subprocess.run([sys.executable, "-B", "-c", script, str(root), str(tmp_path),
                             str(repo)], capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stdout + result.stderr
