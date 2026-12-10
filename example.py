"""Illustrative inputs only; no real listings, salaries or tariff data.

Jordi Martinez, with coding assistance from ChatGPT (2026-11-16); run locally by Jordi. Details in AI_LOG.csv.
"""
from costs import calculate_monthly_cost, calculate_ranking_score, salary_to_hourly_value


if __name__ == "__main__":
    # Convert annual salary (CHF 78,000, 40 h/week) to an hourly time value.
    hourly_value = salary_to_hourly_value(78000, 40)
    # Compute cash cost, commuting time cost and total monthly cost for a sample flat.
    result = calculate_monthly_cost(
        rent_monthly=1800,
        pass_monthly=150,
        commute_minutes_one_way=15,
        office_days_monthly=20,
        hourly_time_value=hourly_value,
    )
    print(f"Assumed time value: CHF {hourly_value:.2f}/hour")
    for label, value in result.items():
        print(f"{label}: {value:.2f}")
    # Compare how different fair-rent weights p shift the ranking score.
    print("Fair-rent preference scores (not cash costs):")
    for p in (0, 0.5, 1):
        score = calculate_ranking_score(result["total_cost_monthly"], 1800, 2000, p)
        print(f"  p={p}: {score:.2f}")
