"""Rule-based Priority Score (proposal Appendix A, FR-10).

Each factor is turned into 0-100, then weighted:
  severity 30%, road importance 20%, nearby hospital/school 20%, duplicate reports 15%, time pending 15%.
Bands: 75-100 Critical, 50-74 High, 25-49 Medium, below 25 Low.
"""

WEIGHTS = {"severity": 0.30, "road": 0.20, "sensitive": 0.20, "duplicates": 0.15, "time": 0.15}
ROAD_SCORE = {"main": 100, "side": 30}
SENSITIVE_SCORE = {"hospital": 100, "school": 80, "none": 0}
BANDS = ("Critical", "High", "Medium", "Low")


def band_for(score):
    if score >= 75:
        return "Critical"
    if score >= 50:
        return "High"
    if score >= 25:
        return "Medium"
    return "Low"


def factors(severity, road, sensitive, report_count, days_pending):
    """The five factors, each 0-100."""
    return {
        "severity": max(0, min(100, severity)),
        "road": ROAD_SCORE.get(road, 30),
        "sensitive": SENSITIVE_SCORE.get(sensitive, 0),
        "duplicates": min(report_count, 6) / 6 * 100,   # 6 or more reports = full marks
        "time": min(days_pending, 7) / 7 * 100,          # 7 or more days waiting = full marks
    }


def priority(severity, road, sensitive, report_count, days_pending):
    """Returns (score, band, reasons) - the reasons make every score explainable."""
    f = factors(severity, road, sensitive, report_count, days_pending)
    total = 0
    for factor_name, weight in WEIGHTS.items():
        total += weight * f[factor_name]      # e.g. 0.30 * severity
    score = round(total)
    reasons = [
        f"severity {f['severity']}/100",
        "main road" if road == "main" else "side road",
        f"{sensitive} within 200 m" if sensitive in ("hospital", "school") else "no hospital/school nearby",
        f"{report_count} report(s)",
        f"{days_pending:.0f} day(s) pending",
    ]
    return score, band_for(score), ", ".join(reasons)
