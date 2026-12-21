# Send ShelfFolio emails with Gmail (simple steps)

ShelfFolio sends the welcome email and order emails from **your-shop-address@gmail.com**.
The address is already in your `.env` file. The only thing missing is a special Gmail password
called an **app password**. It is NOT your normal Gmail password.

## Step 1: Turn on 2-Step Verification (one time)
1. Sign in to your-shop-address@gmail.com, then open https://myaccount.google.com/security
2. Under "How you sign in to Google", click **2-Step Verification** and follow the steps (usually your phone number).
   If it already says "On", go to Step 2.

## Step 2: Make the app password
1. Open https://myaccount.google.com/apppasswords (if it says the page is not available, 2-Step Verification is still off).
2. Type a name, for example `ShelfFolio`, and click **Create**.
3. Google shows 16 letters in a yellow box, like `abcd efgh ijkl mnop`. Copy them now. You will not see them again.

## Step 3: Paste it into ShelfFolio
1. Open the file `.env` in the ShelfFolio folder (right-click, Open with Notepad).
2. Find the line `EMAIL_HOST_PASSWORD=` and paste the 16 letters right after the `=`:
   `EMAIL_HOST_PASSWORD=abcdefghijklmnop`  (spaces do not matter; no quotes)
3. Save the file and **restart the site** (close the server window, then start it again).

## Step 4: Check it works
1. Sign in to your owner account, open **Order Settings**.
2. The email line should say **Connected**. Click **Send a test email** and look in your inbox (and Spam).

If it says "could not be sent", the usual causes are: the normal password was pasted instead of the app
password, 2-Step Verification is off, or the letters were copied wrongly. Make a new app password and try again.

Keep `.env` private. Never send it to anyone or put it on GitHub. If it leaks, delete the app password
in your Google account and make a new one.
