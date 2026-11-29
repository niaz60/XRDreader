"""Tests for the generated CIF-aligned schema (cif_fields.json)."""

import pytest

from diffai.xrdreader.schema import (
    field_for_cif_name,
    load_cif_fields,
    load_field_map,
    load_nexus_fields,
    nexus_path_exists,
)
from diffai.xrdreader.schema.build_cif_fields import field_name

MAPPED = load_field_map()["fields"]
LEGACY_FIELDS = {
    "chemical_formula", "formula_weight", "crystal_structure",
    "space_group_number", "space_group", "lattice_parameters",
    "cell_volume", "formula_units_Z", "database_refs", "xray_density",
    "radiation", "radiation_wavelength",
    "scan_range_2theta", "step_size", "software", "profile_function",
    "reported_phases", "wyckoff_positions", "peak_positions_2theta",
    "fwhm", "miller_indices",
    "measurement_temperature", "synthesis_temperature", "sample_form",
    "measurement_pressure", "measurement_atmosphere", "diffraction_geometry",
    "diffractometer", "facility", "beamline", "instrument",
}  # fmt: skip
# context_temperature (every temperature the paper mentions, no role) is
# not mapped to a CIF item: the roles are in measurement_temperature and
# synthesis_temperature


@pytest.mark.parametrize("entry", MAPPED, ids=lambda e: e["field"])
def test_mapped_field_matches_cif_dictionary(entry):
    # the schema field name must be the one generated from the CIF name
    assert field_for_cif_name(entry["cif"]) == entry["field"]


@pytest.mark.parametrize(
    "entry", [e for e in MAPPED if e["nexus"]], ids=lambda e: e["field"]
)
def test_mapped_nexus_path_exists(entry):
    assert nexus_path_exists(entry["nexus"]), entry["nexus"]


def test_every_legacy_field_is_mapped():
    covered = {e["legacy"] for e in MAPPED if e["legacy"]}
    covered |= {
        e["legacy_fallback"] for e in MAPPED if e.get("legacy_fallback")
    }
    # fields with no IUCr item of the same meaning are XRDreader items
    covered |= {
        e["legacy"]
        for e in load_field_map()["xrdreader_extensions"]
        if e.get("legacy")
    }
    assert covered == LEGACY_FIELDS


def test_nexus_value_maps_use_allowed_values():
    cif = load_cif_fields()["fields"]
    nx = load_nexus_fields()["classes"]
    targets = {
        "diffrn_source_device": nx["NXsource"]["fields"]["type"],
        "diffrn_radiation_probe": nx["NXsource"]["fields"]["probe"],
        "space_group_crystal_system": nx["NXsample"]["fields"][
            "unit_cell_class"
        ],
    }
    for field, vmap in load_field_map()["nexus_value_maps"].items():
        assert set(vmap) <= set(cif[field]["enumeration"]), field
        assert set(vmap.values()) <= set(targets[field]["enumeration"])


def test_nexus_provenance():
    prov = load_nexus_fields()["provenance"]["nexus_definitions"]
    assert prov["version"] == "v2026.01"


def test_provenance_uses_released_dictionaries():
    prov = load_cif_fields()["provenance"]
    assert prov["cif_core.dic"]["version"] == "3.3.0"
    assert prov["cif_pd.dic"]["version"] == "2.5.0"
    assert prov["cif_core_multiblock.dic"]["version"] == "1.1.0"


def test_multiblock_linking_items_present():
    fields = load_cif_fields()["fields"]
    for name in ("structure_id", "cell_structure_id", "diffrn_id",
                 "refln_structure_id", "structure_diffrn_id"):  # fmt: skip
        assert "multiblock" in fields[name]["dictionary"]


def test_every_field_has_a_definition():
    fields = load_cif_fields()["fields"]
    assert len(fields) > 1500
    assert all(f.get("description") for f in fields.values())


@pytest.mark.parametrize(
    "cif_name, expected",
    [
        ("_cell.length_a", "cell_length_a"),
        ("_cell_length_a", "cell_length_a"),  # DDL1 alias
        ("_space_group.name_H-M_alt", "space_group_name_h_m_alt"),
        ("_pd_phase_mass_%", "pd_phase_mass_percent"),  # DDL1 alias
        ("_diffrn_radiation_wavelength", "diffrn_radiation_wavelength_value"),
        ("_symmetry_space_group_name_H-M", "space_group_name_h_m_full"),
    ],
)
def test_cif_names_and_aliases_resolve(cif_name, expected):
    assert field_for_cif_name(cif_name) == expected


def test_template_attributes_are_resolved():
    cell_a = load_cif_fields()["fields"]["cell_length_a"]
    assert cell_a["units"] == "angstroms"
    assert cell_a["contents"] == "Real"


def test_naming_rule():
    assert field_name("_pd_meas.2theta_range_min") == (
        "pd_meas_2theta_range_min"
    )
