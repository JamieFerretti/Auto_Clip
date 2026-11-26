"""Read-only ledger totals; never render configuration or SDK request objects."""
import streamlit as st

from auto_clip.services.api_budget import UsageLedger, usd


@st.fragment(run_every="2s")
def spending_panel(settings, repository):
    ledger = UsageLedger(settings)
    totals = ledger.summary()
    st.subheader("API spending")
    today, held, limit, remaining = st.columns(4)
    today.metric("Today estimated (USD)", f"${usd(totals['today']):.4f}")
    held.metric("Reserved / in progress", f"${usd(totals['held']):.4f}")
    limit.metric("Daily limit (USD)", f"${settings.daily_api_limit_usd:.2f}")
    remaining.metric("Available (USD)", f"${usd(totals['remaining']):.4f}")
    st.caption(f"Budget day: {ledger.day()} ({settings.api_budget_timezone}). Local estimates from recorded usage; unknown usage uses the reserved maximum. This does not include API activity outside Auto_Clip or older untracked calls.")
    with st.expander("API usage details"):
        st.caption(f"All-time estimate: ${usd(totals['total']):.4f} · {totals['requests']} attempts · {totals['input_tokens']} input tokens ({totals['cached_input_tokens']} cached) · {totals['output_tokens']} output tokens")
        rows = ledger.rows()
        sources = {source["id"]: source["project_name"] or source["title"] for source in repository.sources(include_deleted=True)}
        days, videos = {}, {}
        for row in rows:
            for group, key in ((days, row["day"]), (videos, row["video_id"])):
                record = group.setdefault(key, {"Requests": 0, "Input tokens": 0, "Cached input tokens": 0, "Output tokens": 0, "Estimated USD": 0})
                record["Requests"] += 1
                record["Input tokens"] += row["input_tokens"] or 0
                record["Cached input tokens"] += row["cached_input_tokens"] or 0
                record["Output tokens"] += row["output_tokens"] or 0
                record["Estimated USD"] += row["cost_nano"]
        if rows:
            st.markdown("**By day**")
            st.dataframe([{"Day": key, **value, "Estimated USD": float(usd(value["Estimated USD"]))} for key, value in days.items()], hide_index=True)
            st.markdown("**By video**")
            st.dataframe([{"Video": sources.get(key, key[:12]), "Source ID": key[:12], **value,
                "Estimated USD": float(usd(value["Estimated USD"]))} for key, value in videos.items()], hide_index=True)
            st.markdown("**Recent API attempts**")
            st.dataframe([{"Time (UTC)": row["created_at"], "Video": sources.get(row["video_id"], row["video_id"][:12]),
                "Model": row["model"], "Attempt": row["attempt"], "Status": row["status"],
                "Input tokens": row["input_tokens"], "Cached input tokens": row["cached_input_tokens"],
                "Output tokens": row["output_tokens"], "Estimated USD": float(usd(row["cost_nano"])),
                "Reserved maximum USD": float(usd(row["reserved_nano"]))} for row in rows[:100]], hide_index=True)
        else:
            st.info("No API requests recorded yet. Existing cached analysis remains free to reuse.")
