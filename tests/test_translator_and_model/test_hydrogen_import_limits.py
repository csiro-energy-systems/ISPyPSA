import pandas as pd
import pypsa

from ispypsa.pypsa_build.custom_constraints import _add_custom_constraints
from ispypsa.pypsa_build.links import _add_links_to_network
from ispypsa.templater import load_manually_extracted_tables
from ispypsa.translator.custom_constraints import _process_manual_custom_constraints


def test_hydrogen_limits_cap_imports_and_not_exports(
    csv_str_to_df, sample_model_config
):
    """Each hydrogen limit caps the flow into its zone and leaves the flow out free.

    Link costs pull each zone's link as far into the zone as it can go in the first
    snapshot, and as far out in the second. The sub-regional links carry a steady
    100 MW north, which lets N9a import another 100 MW and Q7 another 50 MW.

    Q4 has no limit: AEMO's PLEXOS model and network options report disagree on the
    sign of its CQ-NQ term.
    """
    zone_links = csv_str_to_df("""
        isp_name,  name,               bus0,  bus1,  p_nom,  p_min_pu
        N9a-CNSW,  N9a-CNSW_existing,  N9a,   CNSW,  3000,   -1.0
        Q1-NQ,     Q1-NQ_existing,     Q1,    NQ,    3000,   -1.0
        Q4-CQ,     Q4-CQ_existing,     Q4,    CQ,    3000,   -1.0
        Q7-SQ,     Q7-SQ_existing,     Q7,    SQ,    3000,   -1.0
    """)
    sub_region_links = csv_str_to_df("""
        isp_name,  name,               bus0,  bus1,  p_nom,  p_min_pu
        NNSW-SQ,   NNSW-SQ_existing,   NNSW,  SQ,    100,    1.0
        SQ-CQ,     SQ-CQ_existing,     SQ,    CQ,    100,    1.0
        CQ-NQ,     CQ-NQ_existing,     CQ,    NQ,    100,    1.0
    """)
    links = pd.concat([zone_links, sub_region_links], ignore_index=True)
    hydrogen_limits = {
        name: table[table["constraint_id"].str.endswith("_Hydrogen")]
        for name, table in load_manually_extracted_tables("7.8").items()
        if name in ("custom_constraints_lhs", "custom_constraints_rhs")
    }
    sample_model_config.network.rez_transmission_expansion = False

    network = pypsa.Network()
    network.set_snapshots(["importing", "exporting"])
    for bus in sorted(set(links["bus0"]) | set(links["bus1"])):
        network.add("Bus", bus)
        network.add("Generator", bus, bus=bus, p_nom=10000, p_min_pu=-1.0)
    _add_links_to_network(network, links)
    network.links_t.marginal_cost = pd.DataFrame(
        {name: [1.0, -1.0] for name in zone_links["name"]}, index=network.snapshots
    )

    lhs, rhs, _ = _process_manual_custom_constraints(
        sample_model_config, hydrogen_limits, links, pd.DataFrame()
    )
    network.optimize.create_model()
    _add_custom_constraints(network, rhs, lhs)
    network.optimize.solve_model()
    result = network.links_t.p0[zone_links["name"]].T.reset_index(names="link")

    # Flow is positive from the zone to its sub-region.
    expected = csv_str_to_df("""
        link,               importing,  exporting
        N9a-CNSW_existing,  -1120.0,    3000.0
        Q1-NQ_existing,     -490.0,     3000.0
        Q4-CQ_existing,     -3000.0,    3000.0
        Q7-SQ_existing,     -1100.0,    3000.0
    """)
    pd.testing.assert_frame_equal(result, expected, check_names=False)
