from io import BytesIO
from pathlib import Path
import re
from string import Template
import zipfile

import pandas as pd
import streamlit as st


st.set_page_config(page_title="NGO Fundraising Assistant", page_icon="💛", layout="wide")

DATA_FILE = Path(__file__).with_name("ngo.csv")
REQUIRED_COLUMNS = {
    "donation_id",
    "donor_ref",
    "campaign",
    "amount",
    "donated_on",
    "first_time",
}


def load_donations():
    if not DATA_FILE.is_file():
        st.error(f"Could not find the donation data file: {DATA_FILE.name}")
        st.stop()

    try:
        donations = pd.read_csv(DATA_FILE)
    except (OSError, pd.errors.ParserError, UnicodeDecodeError) as error:
        st.error(f"Could not read {DATA_FILE.name}: {error}")
        st.stop()

    missing_columns = REQUIRED_COLUMNS.difference(donations.columns)
    if missing_columns:
        st.error(
            "The donation data is missing required columns: "
            + ", ".join(sorted(missing_columns))
        )
        st.stop()

    donations["amount"] = pd.to_numeric(donations["amount"], errors="coerce")
    donations["donated_on"] = pd.to_datetime(
        donations["donated_on"], errors="coerce"
    )
    donations = donations.dropna(
        subset=["donation_id", "donor_ref", "campaign", "amount", "donated_on"]
    ).copy()
    donations["first_time"] = (
        donations["first_time"].astype(str).str.strip().str.lower().isin(
            {"yes", "true", "1"}
        )
    )
    if donations.empty:
        st.error("The donation data does not contain any valid donation records.")
        st.stop()

    donations["month"] = donations["donated_on"].dt.to_period("M")
    return donations


def format_amount(amount):
    return f"{amount:,.2f}".rstrip("0").rstrip(".")


def letter_template(first_time):
    if first_time:
        opening = (
            "Welcome, and thank you for making your first gift to the "
            "$campaign campaign. Your decision to give is a meaningful first "
            "step, and we're grateful you chose to be part of this work."
        )
    else:
        opening = (
            "Thank you for standing with the $campaign campaign once again. "
            "Your continued generosity sustains this work, and we deeply value "
            "your ongoing partnership."
        )
    return (
        "Dear $donor_name,\n\n"
        f"{opening}\n\n"
        "Together, supporters have contributed $campaign_total across "
        "$gift_count gifts to the $campaign campaign. Your gift of "
        "$donation_amount adds to that collective impact.\n\n"
        "We appreciate your trust and the difference your support makes "
        "possible. Thank you for being part of our community.\n\n"
        "With gratitude,\n$signature\n$organization"
    )


def make_letter(
    donation,
    donor_name,
    organization,
    signature,
    campaign_total,
    gift_count,
    template_text=None,
):
    fields = {
        "donor_name": donor_name,
        "campaign": donation["campaign"],
        "donation_amount": format_amount(donation["amount"]),
        "campaign_total": format_amount(campaign_total),
        "gift_count": f"{gift_count:,}",
        "organization": organization,
        "signature": signature,
    }
    template = Template(template_text or letter_template(donation["first_time"]))
    return template.safe_substitute(fields)


def answer_question(question, donations, monthly_totals):
    normalized_question = question.casefold()
    available_months = sorted(monthly_totals.index, reverse=True)

    mentions_month = any(
        str(period) in normalized_question
        or period.start_time.strftime("%B").casefold() in normalized_question
        for period in available_months
    )
    if mentions_month or any(
        word in normalized_question for word in ("month", "board", "monthly")
    ):
        selected_period = next(
            (
                period
                for period in available_months
                if str(period) in normalized_question
                or period.start_time.strftime("%B").casefold() in normalized_question
            ),
            available_months[0],
        )
        month_donations = donations[donations["month"] == selected_period]
        campaign_totals = month_donations.groupby("campaign")["amount"].sum()
        leading_campaign = campaign_totals.idxmax()
        previous_total = monthly_totals.get(selected_period - 1, 0)
        comparison = (
            f"{(monthly_totals[selected_period] - previous_total) / previous_total * 100:+.1f}% "
            f"from the prior month"
            if previous_total
            else "There were no recorded donations in the prior month."
        )
        return (
            f"Board summary for {selected_period}: "
            f"{format_amount(monthly_totals[selected_period])} from "
            f"{len(month_donations)} donations by "
            f"{month_donations['donor_ref'].nunique()} donors. "
            f"{leading_campaign} led with "
            f"{format_amount(campaign_totals[leading_campaign])}. "
            f"Month-over-month change: {comparison}."
        )

    campaign = next(
        (
            name
            for name in sorted(donations["campaign"].unique(), key=len, reverse=True)
            if name.casefold() in normalized_question
        ),
        None,
    )
    if campaign:
        records = donations[donations["campaign"] == campaign]
        return (
            f"The {campaign} campaign raised "
            f"{format_amount(records['amount'].sum())} across {len(records)} "
            f"donations from {records['donor_ref'].nunique()} donors."
        )

    if any(word in normalized_question for word in ("letter", "thank", "donor")):
        return (
            "Open the Thank-you letters tab to preview a personalized letter. "
            "First-time donors receive a welcoming tone; repeat donors receive "
            "a message recognizing their ongoing support. You can edit both "
            "templates and download letters in bulk."
        )

    if any(word in normalized_question for word in ("total", "raised", "fundrais", "donation")):
        return (
            f"Across all campaigns, the dataset records "
            f"{format_amount(donations['amount'].sum())} from {len(donations)} "
            f"donations and {donations['donor_ref'].nunique()} donors. Ask about "
            "a campaign or month for a breakdown."
        )

    return (
        "I can summarize monthly fundraising, report campaign totals, and guide "
        "you through thank-you letters. Try asking “Show the March board "
        "summary” or “How much did Education raise?”"
    )


def safe_filename(value):
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value)).strip("._")
    return cleaned or "donation"


donations = load_donations()
campaign_totals = donations.groupby("campaign")["amount"].sum().sort_values(
    ascending=False
)
monthly_totals = donations.groupby("month")["amount"].sum().sort_index()
total_raised = donations["amount"].sum()
unique_donors = donations["donor_ref"].nunique()

st.title("NGO Fundraising Assistant")
st.caption("Donation insights and donor communications, powered by ngo.csv")

chat_tab, overview_tab, letters_tab = st.tabs(
    ["Fundraising assistant", "Fundraising overview", "Thank-you letters"]
)

with chat_tab:
    st.subheader("Ask about your fundraising")
    st.caption(
        "This assistant answers from ngo.csv. Donor data stays local to this app."
    )
    if "chat_history" not in st.session_state:
        st.session_state.chat_history = []

    if not st.session_state.chat_history:
        st.chat_message("assistant").write(
            "Hello! I can summarize a month, report on a campaign, or help you "
            "prepare donor thank-you letters."
        )
    for message in st.session_state.chat_history:
        st.chat_message(message["role"]).write(message["content"])

    question = st.chat_input("Ask about campaigns, monthly fundraising, or letters")
    if question:
        st.session_state.chat_history.append(
            {"role": "user", "content": question}
        )
        response = answer_question(question, donations, monthly_totals)
        st.session_state.chat_history.append(
            {"role": "assistant", "content": response}
        )
        st.rerun()

with overview_tab:
    metric_columns = st.columns(4)
    metric_columns[0].metric("Total raised", format_amount(total_raised))
    metric_columns[1].metric("Donations", f"{len(donations):,}")
    metric_columns[2].metric("Donors", f"{unique_donors:,}")
    metric_columns[3].metric(
        "Average gift", format_amount(donations["amount"].mean())
    )

    chart_columns = st.columns(2)
    with chart_columns[0]:
        st.subheader("Giving by campaign")
        campaign_chart = campaign_totals.rename("Amount").reset_index()
        campaign_chart = campaign_chart.set_index("campaign")
        st.bar_chart(campaign_chart)
    with chart_columns[1]:
        st.subheader("Monthly donations")
        monthly_chart = monthly_totals.rename("Amount").reset_index()
        monthly_chart["month"] = monthly_chart["month"].astype(str)
        st.bar_chart(monthly_chart.set_index("month"))

    st.subheader("Monthly fundraising summary for the board")
    month_options = [str(month) for month in monthly_totals.index]
    selected_month = st.selectbox(
        "Report month",
        options=month_options,
        index=len(month_options) - 1,
        key="board_month",
    )
    selected_period = pd.Period(selected_month, freq="M")
    month_donations = donations[donations["month"] == selected_period]
    month_total = month_donations["amount"].sum()
    month_campaigns = month_donations.groupby("campaign")["amount"].sum()
    leading_campaign = month_campaigns.idxmax()
    previous_month = selected_period - 1
    previous_total = monthly_totals.get(previous_month, 0)
    if previous_total:
        change = (month_total - previous_total) / previous_total * 100
        comparison = (
            f"{change:+.1f}% compared with {previous_month} "
            f"({format_amount(previous_total)})."
        )
    else:
        comparison = (
            f"No donations were recorded in the preceding month ({previous_month})."
        )

    st.markdown(
        f"In **{selected_month}**, {len(month_donations)} donations from "
        f"{month_donations['donor_ref'].nunique()} donors raised "
        f"**{format_amount(month_total)}**. The leading campaign was "
        f"**{leading_campaign}**, raising "
        f"{format_amount(month_campaigns[leading_campaign])}. "
        f"Giving was {comparison}"
    )

    st.subheader("Monthly totals")
    monthly_table = monthly_totals.rename("Amount raised").to_frame()
    monthly_table.index = monthly_table.index.astype(str)
    st.dataframe(monthly_table, width="stretch")

with letters_tab:
    st.subheader("Create a thank-you letter")
    st.caption(
        "The source file has donor references rather than names. Enter a name for "
        "the preview; bulk letters use each donor reference as the recipient name. "
        "First-time and repeat donors use different default tones."
    )

    left_column, right_column = st.columns([1, 1])
    with left_column:
        organization = st.text_input("Organization name", value="Our Organization")
        signature = st.text_input("Sign-off name", value="The Fundraising Team")
        st.session_state.setdefault("first_time_template", letter_template(True))
        st.session_state.setdefault("repeat_template", letter_template(False))
        with st.expander("Customize letter templates"):
            st.caption(
                "Use these placeholders: $donor_name, $campaign, "
                "$donation_amount, $campaign_total, $gift_count, $organization, "
                "$signature."
            )
            st.text_area(
                "First-time donor template",
                height=220,
                key="first_time_template",
            )
            st.text_area(
                "Repeat donor template",
                height=220,
                key="repeat_template",
            )
        campaign_filter = st.selectbox(
            "Campaign for bulk download",
            options=["All campaigns"] + sorted(donations["campaign"].unique()),
        )
        if campaign_filter == "All campaigns":
            letter_donations = donations
        else:
            letter_donations = donations[donations["campaign"] == campaign_filter]

        selected_donation_id = st.selectbox(
            "Donation to preview",
            options=letter_donations["donation_id"].tolist(),
            format_func=lambda donation_id: (
                f"{donation_id} · "
                f"{letter_donations.loc[letter_donations['donation_id'] == donation_id, 'donor_ref'].iloc[0]} · "
                f"{letter_donations.loc[letter_donations['donation_id'] == donation_id, 'campaign'].iloc[0]}"
            ),
        )
        selected_donation = letter_donations[
            letter_donations["donation_id"] == selected_donation_id
        ].iloc[0]
        donor_name = st.text_input(
            "Recipient name",
            value=str(selected_donation["donor_ref"]),
            help="This name is used in the preview only.",
        )
        preview_campaign_donations = donations[
            donations["campaign"] == selected_donation["campaign"]
        ]
        preview_text = make_letter(
            selected_donation,
            donor_name.strip() or "Friend",
            organization.strip() or "Our Organization",
            signature.strip() or "The Fundraising Team",
            preview_campaign_donations["amount"].sum(),
            len(preview_campaign_donations),
            st.session_state[
                "first_time_template"
                if selected_donation["first_time"]
                else "repeat_template"
            ],
        )

    with right_column:
        st.markdown("#### Letter preview")
        st.text_area("Preview", value=preview_text, height=360, disabled=True)
        st.caption(
            "The letter uses the campaign's total recorded donations as a concrete "
            "impact measure; it does not claim unverified program outcomes."
        )

    if st.button("Prepare bulk letters", type="primary"):
        archive = BytesIO()
        with zipfile.ZipFile(archive, mode="w", compression=zipfile.ZIP_DEFLATED) as bundle:
            for _, donation in letter_donations.iterrows():
                campaign_records = donations[
                    donations["campaign"] == donation["campaign"]
                ]
                letter = make_letter(
                    donation,
                    str(donation["donor_ref"]),
                    organization.strip() or "Our Organization",
                    signature.strip() or "The Fundraising Team",
                    campaign_records["amount"].sum(),
                    len(campaign_records),
                    st.session_state[
                        "first_time_template"
                        if donation["first_time"]
                        else "repeat_template"
                    ],
                )
                filename = (
                    f"{safe_filename(donation['donation_id'])}_"
                    f"{safe_filename(donation['donor_ref'])}.txt"
                )
                bundle.writestr(filename, letter)

        st.download_button(
            "Download thank-you letters (.zip)",
            data=archive.getvalue(),
            file_name="thank-you-letters.zip",
            mime="application/zip",
        )
        st.caption(
            f"Prepared {len(letter_donations)} letters, one per donation record."
        )
