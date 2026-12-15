# Getting an Instagram token for a page

Do this once per page you own. Takes about 15 minutes for the first one
and about 5 for each one after, because steps 1–3 are shared.

Nothing here involves an Instagram password. If a page's password is the
only thing you have, you still need to do all of this — the Graph API has
no password login, by design.

## What you end up with

Two values per page:

- an **Instagram User ID** — a long number, not the handle
- a **long-lived access token** — valid 60 days, refreshable

The id goes in `reels/pages.json`. The token goes in `.env`, which is
gitignored. Never put a token in `pages.json`, and never commit one.

## 1. Make each page a Professional account

In the Instagram app, signed in as that page:

Settings → Account type and tools → Switch to professional account →
pick **Creator** (or Business) → pick a category.

Reels publishing via the API does not work on a personal account.

## 2. Link each page to a Facebook Page

Still in Instagram: Settings → Account type and tools → Sharing to other
apps → Facebook → connect. Make a Facebook Page for it if none exists;
it can be empty, it exists only to satisfy Meta's permission model.

## 3. Make one Meta app (shared across all your pages)

https://developers.facebook.com/apps → Create app → **Business** type.

Then: Add product → **Instagram Graph API**. Under App settings → Basic,
note the App ID and App Secret.

Add yourself under App roles → Roles as an admin if you are not already.

## 4. Get a token in the Graph API Explorer

https://developers.facebook.com/tools/explorer

- Meta App: the app from step 3
- User or Page: **User token**
- Add these permissions:
  - `instagram_basic`
  - `instagram_content_publish`
  - `pages_show_list`
  - `pages_read_engagement`
  - `business_management`
- Generate Access Token → approve, selecting every Facebook Page that is
  linked to a page you want to post to.

You now hold a **short-lived** token (about 1 hour). That is fine; the
next step trades it in.

## 5. Find each page's Instagram User ID

Still in the Explorer, run:

    me/accounts?fields=name,instagram_business_account{id,username}

Every linked page comes back with its `instagram_business_account.id`
and its `username`. Match the username to the handle and keep the id.

That id is what `ig_user_id` wants in `pages.json`.

## 6. Trade up to a long-lived token

In the Explorer, or in a terminal:

    https://graph.facebook.com/v21.0/oauth/access_token
      ?grant_type=fb_exchange_token
      &client_id=APP_ID
      &client_secret=APP_SECRET
      &fb_exchange_token=SHORT_LIVED_TOKEN

The `access_token` it returns lasts 60 days.

## 7. Put the values in place

In `reels/pages.json`, fill the id in:

    {
      "handle": "djp.relationships",
      "delivery": "api",
      "ig_user_id": "17841400000000000",
      "token_env": "IG_TOKEN_DJP_RELATIONSHIPS"
    }

In `.env` — which is gitignored, and must stay that way:

    IG_TOKEN_DJP_RELATIONSHIPS=EAAG...
    IG_TOKEN_DIVYAJAIN_EMOTIONS=EAAG...

One token per page. They can be the same user token if one token covers
several pages, but keeping them separate means revoking one page does not
break the others.

## 8. Check it

    python -m reels.run doctor

Each configured page should turn from `✗ no ig_user_id/token` to `✓`.
`doctor` calls the API and prints the username it gets back, so if the
token points at the wrong account you will see it here rather than after
a reel has already gone out.

Then a dry run, which posts nothing:

    python -m reels.run publish

## Keeping it alive

A long-lived token expires after 60 days. Refresh it by repeating step 6
with the current token as `fb_exchange_token`, any time before it lapses.
If it does lapse, publishing fails loudly and nothing is lost — the plan
stays in the ledger and goes out once the token is replaced.

## Limits worth knowing

- 50 API posts per account per rolling 24 hours. The pipeline tracks this.
- The video must be reachable at a public URL. Instagram fetches it; you
  cannot upload bytes directly. That is what `REELS_UPLOAD_BACKEND` is for.
- Meta rejects reels over 1 GB or 15 minutes. Nothing here comes close.
