"""Render operating evidence for one frozen queue experiment without a web server."""
from html import escape


def render(report):
    if report["experiment"] != 3 or report["model_release"] != "hold":
        raise ValueError("unexpected shadow queue scorecard")
    names = {"ordinary":"Ordinary arrivals","release_burst":"Delayed batch arrival","cold_start_mix":"Cold-start cohort shift"}
    policies = {"threshold":"Immediate threshold","arrival_cap":"Daily arrival cap","scheduled_rank":"Scheduled score ranking"}
    parts = ["<h2>Shadow review staffing</h2><p>Same attempts within each workload. Expand a workload to compare review yield and daily capacity. Model release remains HOLD.</p>"]
    for scenario, name in names.items():
        parts.append(f"<details><summary>{name}</summary><div style='overflow-x:auto'><table><thead><tr>" +
            "".join(f"<th scope='col'>{h}</th>" for h in ("Policy","Attempts","Sent","True positives","False alarms","Days over budget"))+"</tr></thead><tbody>")
        for key, title in policies.items():
            r = report["scenarios"][scenario][key]
            v = r["overall"]
            cells=(v["n"],v["selected"],v["tp"],v["fp"],r["days_over_budget"])
            parts.append(f"<tr><th scope='row'>{title}</th>"+"".join(f"<td>{x:,}</td>" for x in cells)+"</tr>")
        parts.append("</tbody></table></div></details>")
    trace=report["first_burst_difference"]
    if trace:
        def at(ts):
            return "not dispatched" if ts is None else f"day {ts//86400}, {ts%86400//3600:02d}:{ts%3600//60:02d}:{ts%60:02d} UTC"
        parts.append("<p>First changed timed decision: "+escape(trace["id"])+". Ordinary: "+at(trace["ordinary_dispatch"])+
                     ". Delayed batch: "+at(trace["burst_dispatch"])+".</p>")
    else:
        parts.append("<p>No scheduled decisions changed under the fixed batch-release disruption.</p>")
    return "".join(parts)
