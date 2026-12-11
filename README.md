# Creator Finder

Creator Finder is a local web app for researching YouTube, TikTok, and Instagram creators by topic and preparing individual outreach messages.

## Run with Docker

Copy `.env.example` to `.env` and add a [YouTube Data API key](https://developers.google.com/youtube/registering_an_application) and an [Apify API token](https://console.apify.com/settings/integrations) for Instagram. You can start without keys and use manual entry.

To enable spreadsheet deduplication, set `OUTREACH_SHEET_ID` to the spreadsheet ID and `OUTREACH_SHEET_GID` to the tab ID from its URL. The tab must be readable without signing in and have the columns **Name / Username**, **Social Links**, and **Email** in A–C. Keep these settings in your local `.env`.

On this PC, the project image is already built. To start it or reload credentials after editing `.env`:

```powershell
docker compose -p creator-finder up -d --no-build --pull never
```

Open [Creator Finder](http://localhost:8080). Change `CREATOR_PORT` in `.env` if 8080 is in use. Click **Health check** to check credentials and see errors from the last search. Docker uses `/healthz` to check that the web server is responding independently of provider availability.

For a fresh build, the Dockerfile defaults to the official `python:3.13-slim-bookworm` base. After the base image is available locally, run `docker compose -p creator-finder up -d --build`. Set `CREATOR_BASE_IMAGE` to use another locally available Linux image with Python 3.10 or newer. The initial build on this PC reused its existing Microsoft Playwright Python base. Creator Finder itself has no third-party Python or JavaScript dependencies.

## Search and outreach

- Enter up to five comma-separated topics. Each topic uses one YouTube search call, with up to 50 videos on the first page of a new search. Multiple videos from the same channel appear under one creator. Instagram uses Apify to search posts and reels and look up public profiles. Results from finished searches appear while the other topics or platforms are still running. The results summary shows how many creators were loaded before filters and how many were hidden by outreach status. Apify requests use bounded result counts and run times, and the free plan controls its monthly cutoff.
- New YouTube searches prioritize English. The **English audio (YouTube)** filter keeps matching YouTube videos whose default audio is reported as English. An unknown label means the result has no usable audio-language tag. Searches saved before this feature can be run again to fetch audio labels.
- Creator rows show subscriber or follower counts when available. For a manually added creator, enter the count in **Add post manually**.
- **Previous** and **Next** page through loaded creators ten at a time. **Load more from YouTube** looks for ten new creators that pass your filters. It checks up to three additional YouTube pages per click, holds any extra matches for the next click, and reports if it found fewer. Older results may require an extra YouTube search call to recover the first continuation token.
- **Load more from Instagram** requests a larger batch of posts and reels from Apify and merges the results. Apify's free access may stop at its first page. **Load more from TikTok** opens the selected topic in TikTok for manual review and importing.
- For TikTok, click a topic under **Search on TikTok** to open the platform's search in your browser. Use **Add post manually** to bring a matching result into Creator Finder. This flow uses no Apify credits.
- Use **Import profile links** to paste up to 50 YouTube channel, Instagram profile, or TikTok profile URLs, one per line. Enter an optional **Content topic** to tag the new profiles and prefill their draft game. You can mix platforms in a batch. The app skips duplicate, saved, and contacted profiles and keeps imported profiles across restarts. Instagram and YouTube check public business emails. TikTok saves the profile for manual outreach, and you can add a business email when available.
- Creator results include profile and content links. The app shows emails labeled for business in public bios or descriptions and dedicated public business-email fields when supplied. If a YouTube channel description has no business email, the app checks its matching videos and links to the video that supplied the address. **Check channel About** is the manual fallback for YouTube's Business Inquiry Email.
- Use **Add email** or **Edit email** under **Business email** to save an address for that creator. Gmail uses the saved address, and the app keeps it in SQLite across searches and Docker restarts.
- Open **Campaigns** to create or edit a campaign, its default games, its Gmail subject and body, and its shared TikTok and Instagram DM template. Selecting a campaign fills **Search topics**, which you can edit for the current search. Use `{{creator}}`, `{{game}}`, `{{campaign}}`, and `{{platform}}` in templates. Existing `{{content}}` placeholders still work.
- Results, saved searches, and newly added or imported profiles belong to the selected campaign. **Earlier results** shows records saved before the app tracked which campaign a search belonged to.
- Use **Move** on an imported profile to transfer it to another campaign. Existing sent marks stay with the campaign where they were recorded.
- The active campaign supplies the draft template. Choose the game when several matches are available, or enter it for a profile without matching content. Switching campaigns inside a draft applies to that draft and its **Mark sent** action.
- **Hide creators already in the spreadsheet** compares profile and post links, corroborated usernames, and exact business emails from the original result against the linked Medal outreach tab. Creator Finder refreshes the sheet for each **Search**, **Load more**, TikTok search link, and manual add or import. Editing an existing creator’s email updates their outreach address without changing their sheet match. TikTok’s own search page shows its regular results, and Creator Finder filters the posts you bring into the app. The checkbox remembers your choice.
- The Gmail icon opens the draft preview. **Personal note** is prefilled with a reference to a matching post when a usable title is available. You can edit or clear it. The note appears after the greeting and is included in copied, prefilled, and directly sent email. With Gmail draft access, choose **Open draft in Gmail** to open the editable draft with your default signature. Review and send in Gmail, then record the email through the row's **Actions** menu. **Copy message & open Gmail** fills the recipient and subject. Find the logo under **Campaigns → Gmail → Medal logo in Gmail**.
- **Preview & send with Gmail** can send the saved campaign template together with the signature for the configured Gmail address. Review the sender, recipient, subject, and body before clicking **Send email**. A confirmed send marks the email sent for the draft’s campaign. **Send a test to my own inbox** skips outreach tracking.
- The TikTok draft button copies the message and opens the same profile as the creator name. Click **Message** on TikTok and paste the draft. The Instagram draft button copies the message and opens the chat when a chat link is available.
- After sending an email or DM, click **Mark sent** and check the channel. The app records the date for that campaign. Use **Contacted** to view current campaign marks and **Earlier outreach** to view marks saved before campaign tracking. The **Uncontacted** results filter excludes creators with sent marks in any campaign or earlier outreach. Uncheck a channel to correct a campaign mark.
- When a creator joins, select the campaign they joined and type their name or handle in **Contacted → Find creator by name**. The lookup searches creators marked as emailed or messaged across every campaign and earlier outreach. Click **Mark joined** on their row. The **Joined** tab lists creators across all campaigns with the date each was marked. Use **Search joined creators** to filter that list, and **Remove mark** to correct an entry.
- Choose **Contact later** from a row's **Actions** menu to save the creator for follow-up. Open **Contact later** to find them and choose **Remove from Contact later** to clear the flag.
- Choose **Ignore** from **Actions** to hide a creator from current and future results. Open **Results → Filters**, set **Outreach** to **Ignored**, and choose **Restore** on their row. Ignoring a creator preserves their outreach marks.
- Choose **Mark off-topic** from **Actions** to hide a post’s match for one topic in the selected campaign. Open **Results → Filters → Outreach → Off-topic** and choose **Restore match** to show it again.

Campaigns, outreach marks, joined creators, and Contact later entries are stored in SQLite. Docker keeps the database in the named `outreach-data` volume across container recreations. Local Python runs use `.data/outreach.sqlite3` by default.

## Apify fallback

The main list restores the latest search and its topics from SQLite when you reload the page or restart Docker. Restoration does not call the search providers. If the database is empty, opening the app in a browser that already has older results imports its newest search into the shared database. **Saved results** shows earlier results from this browser with the date they were retrieved. **Add post manually** accepts a post link, creator profile, and topic. It also accepts an optional business email and the TikTok **Message** link copied from a creator profile. YouTube searches remain independent of Apify. The search database uses the same persistent Docker volume as outreach marks. The browser keeps its older archive, manually added posts, and templates in local storage.

## Local development

### Connect Gmail for prefilled drafts and direct sending

1. Enable the Gmail API in a Google Cloud project. Create an OAuth **Web application** client and register the exact redirect URL displayed under **Gmail settings**. With the app on port 8081, use `http://localhost:8081/api/gmail/callback`.
2. Set `GMAIL_CLIENT_ID`, `GMAIL_CLIENT_SECRET`, and `GMAIL_SENDER` in your local `.env`. Use your Medal Gmail address as the sender. Set `GMAIL_REDIRECT_URI` if you registered a different supported localhost URL. Recreate the app container with your usual Compose project settings.
3. Open Creator Finder at the same localhost address, then choose **Gmail settings → Connect Gmail** and sign in with your Medal account. The app uses Gmail send access and Gmail settings access for the signature. If the OAuth project is in testing mode, allow the Medal account as a test user. Your Google Workspace administrator may need to allow the app.
4. Open a creator’s email draft, choose **Preview & send with Gmail**, enable **Send a test to my own inbox**, and click **Send test email**. Check the signature and logo before sending outreach.
5. Prefilled drafts use the [Gmail MCP server](https://developers.google.com/workspace/gmail/api/guides/configure-mcp-server). Enable it for the Google Cloud project and authorize the `https://www.googleapis.com/auth/gmail.drafts.create` scope. Reconnect an existing Gmail connection to grant draft access. Set the configured sender as the default **Send mail as** address and select its signature for new mail.

```powershell
python app.py
python -m unittest discover -s tests
node --check public/app.js
```
