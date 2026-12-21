# Setting up order alerts: text messages and Messenger

ShelfFolio can alert you (and your shoppers) by **text message (SMS)**, and **Facebook Messenger**. The code is finished and sends for real. It only needs accounts and keys that **only you can create**, because they need your own identity, phone number and payment details. Nothing is sent, or pretended to be sent, until the keys are in `.env`.

Until you add keys, nothing breaks: new orders still land in your ShelfFolio inbox, and each order shows tap-to-open links (Text, Messenger) so you can reach the shopper by hand.

After adding keys, restart the site and run:

    python manage.py check_messaging

It asks Semaphore and Meta whether your keys really work, and sends nothing to customers. The **Order Settings** page then shows a green **Connected** badge for each channel that has its keys.

Meta app review (Part 3) is decided by Meta, not by us. It can take days or weeks, and it can be refused. Part 1 (texts) does not depend on Meta, so do it first.

---

## Part 1. Text messages with Semaphore (Philippines)

Semaphore is a Philippine SMS service with a simple API and pay-as-you-go credits (one credit is about one 160-character text). Check the current prices on semaphore.co before you top up.

1. Go to **semaphore.co** and press **Sign up**. Use your own email and mobile number.
2. Log in, open **Billing** (or **Buy Credits**) and buy a small amount of credits to start. This needs your own payment method.
3. Open **API** in the menu and copy your **API key**.
4. **Sender name.** Semaphore needs a sender name to send. If your account has a default one, you can skip this. If texts fail with a sender name error, register a sender name in your Semaphore account and wait for them to approve it, then put it in `SEMAPHORE_SENDER_NAME`.
5. Put these in your `.env`:

        SMS_PROVIDER=semaphore
        SEMAPHORE_API_KEY=paste-your-key-here
        SEMAPHORE_SENDER_NAME=            # only if Semaphore told you to

6. Restart ShelfFolio. In **Order Settings** tick "Text me about orders", enter your 09xx mobile number and Save. Place a test order. Check `check_messaging` shows your credit balance.

Good to know:
- Texts to shoppers only go out when the shopper ticked "Text message" at checkout.
- A message that starts with the word "TEST" is silently not sent by Semaphore.
- If your credits run out, the order still works. The message is recorded as **Failed** on the order page, with the reason.

---

## Part 2. Accounts you need for Meta (Facebook)

You need all of these before the developer app (Part 3). Each one needs your own login and identity.

1. **A personal Facebook account** (your own). Meta requires a real person to own business tools.
2. **A Facebook Page for your shop** (facebook.com/pages/create). This is the "face" that sends the alerts. Name it after your store. Customers will see messages as coming from this Page.
3. **A Meta Business portfolio** (business.facebook.com, "Create account"). Add your Page to it. Meta may later ask you to **verify your business** with documents (for example a DTI/SEC registration or a utility bill). Whether and what they ask for is Meta's decision.

---

## Part 3. The Meta developer app (Messenger)

1. Go to **developers.facebook.com** with your personal Facebook login and register as a developer.
2. **My Apps > Create App.** Choose the use case for **messaging / "Engage with customers on Messenger"**. Attach your Business portfolio when asked. Name the app, for example "My Shop Alerts".
3. Open **Settings > Basic**. Copy the **App Secret** into `.env` as `META_APP_SECRET`. (Never share it or paste it in chat.)
4. In the app, add the **Messenger** product and press **Add or remove Pages**. Select your shop Page, and **Generate token**. Copy the **Page access token** into `.env` as `META_PAGE_ACCESS_TOKEN`. Also note your **Page ID** (Page > About > Page transparency, or shown in the Messenger settings) and put it in `META_PAGE_ID`.
   - The generated token can expire. For a long-lasting token, create a **System User** in Business Settings, give it your Page and the `pages_messaging` permission, and generate a never-expiring token. Meta's pages change often, so follow their on-screen steps.
5. **The webhook.** This lets ShelfFolio learn who a person is when they message your Page (needed because Meta never lets us message by name or @handle).
   1. Your site must be online on **https** (see `docs/deployment.md`). Set `SITE_URL` in `.env`.
   2. Make up a long random phrase and put it in `.env` as `META_VERIFY_TOKEN`. Restart the site.
   3. In the app: Messenger > Webhooks. Callback URL: `https://YOUR-SITE/webhooks/meta/`. Verify token: the same phrase. Press Verify and Save.
   4. Run `python manage.py setup_messenger` once. It adds the Page's **Get Started** button, subscribes the Page to **messages**, **messaging_postbacks** and **messaging_referrals**, and creates the order-update template.
7. Put everything in `.env` (see `.env.example`):

        META_PAGE_ACCESS_TOKEN=...
        META_PAGE_ID=...
        META_APP_SECRET=...
        META_VERIFY_TOKEN=your-long-random-phrase

### Permissions and Meta app review

While your app is in **Development mode**, it only works for people with a role on the app (you, plus testers or developers you add under App roles). That is enough to test your own alerts end to end.

To message **real shoppers**, switch the app to **Live** and get Meta's approval ("App Review") for:
- **pages_messaging** (Messenger)
- **pages_manage_metadata** (webhook subscription)
- **page_utility_messaging** (order updates later than 24 hours)
- Possibly **Advanced Access** and **business verification**, depending on what Meta asks.

For each permission Meta wants a short **screencast** showing how the feature is used, a **privacy policy URL** (the site has one at `/privacy/`), and a written explanation. A simple honest description works: "We send the shop owner and the customer an update about their own order, only after they message our Page." Meta decides if, and how fast, you are approved. We cannot speed it up or guarantee it. If you are refused, read the reason, fix it, and resubmit.

If you want, ask Claude to draft the app review text and a script for the screencast.

---

## How linking works (and why)

Meta only allows a Page to message someone who **messaged the Page first**. For **24 hours after their last message** it can send any text. Later than that it only accepts a **utility message**: a template approved by Meta (`setup_messenger` creates it). Meta lists utility messages for only some countries; the Philippines is reported to be one.

As soon as someone connects, the Page replies with their order's status, items and total. Later status changes are sent automatically.

- **You (the owner):** in Order Settings, tick "Message me on Messenger", then tap **Tap to link your account**, press **Send** in the chat that opens. (Or send your Page the text `LINK YOURCODE`, shown on that page.) Do it from the Facebook account where you want alerts. After that, new orders message you there. More than 24 hours after you last messaged your Page, the alert goes out as the utility template.
- **Shoppers:** if they chose Messenger at checkout, their order page shows a button "Open Messenger and press Send". Once they do, updates for that order are sent there, automatically. A shopper with an account only has to do this once. Their tracking link always works regardless.

Every attempt is listed under **Messages sent outside ShelfFolio** on the order page, with Sent, Failed or Not connected, and the reason. Alerts are never reported as sent unless the provider accepted them.

## Quick checklist

- [ ] Semaphore account, credits, API key, in `.env`
- [ ] Facebook Page, Business portfolio
- [ ] Developer app, App Secret, Page token, Page ID, verify token in `.env`
- [ ] Webhook set to `https://YOUR-SITE/webhooks/meta/` and subscribed
- [ ] `python manage.py check_messaging` shows success
- [ ] Linked yourself (Order Settings), placed a test order
- [ ] Meta App Review approved and app switched to Live (needed for real shoppers)

Meta's dashboard names and rules change often. If a step does not match what you see, check Meta's current documentation (developers.facebook.com/docs/messenger-platform). If `META_GRAPH_VERSION` is ever retired, set a newer one in `.env`.
