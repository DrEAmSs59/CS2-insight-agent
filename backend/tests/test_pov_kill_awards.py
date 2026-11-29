from app.pov_kill_awards import weapon_awards

import pytest


def test_weapon_values_follow_vdata_inheritance_and_change_without_code_changes():
    data = {
        "weapon_base": {"m_nKillAward": 301},
        "equipment": {"_base": "weapon_base"},
        "weapon_ak47": {"_base": "weapon_base"},
        "weapon_taser": {"_base": "equipment", "m_nKillAward": 102},
    }
    assert weapon_awards(data) == {"defaultAward": 301, "weapons": {"ak47": 301, "taser": 102}}
    data["weapon_taser"]["m_nKillAward"] = 55
    assert weapon_awards(data)["weapons"]["taser"] == 55
    data["weapon_ak47"]["_base"] = "missing"
    with pytest.raises(ValueError, match="Invalid CS2 weapon"):
        weapon_awards(data)
