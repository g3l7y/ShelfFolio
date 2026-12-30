# Shopper accounts

Shoppers have an account **per store**, completely separate from owner accounts.

* **Sign-up** asks for real name, username, email, password (twice), address (house no. and
  street, barangay (optional), city, province) and contact number. The shopper is logged in, gets a
  welcome email ("Welcome to <store name>"), is sent to the store homepage and sees an optional,
  closable "Connect your social media" pop-up (it saves the profile links they paste, such as Facebook or Instagram; closing
  it connects nothing).
* **Log in** with username + password. Accounts made before usernames existed can still log in
  with their email once, and are then asked to complete their profile.
* **Google**: a Google email never seen at that store acts as a sign-up. The account is created and
  the shopper must fill in the set-up pop-up (real name, username, password, address, number); the
  store cannot be used until it is done. Then: welcome email, social pop-up, homepage. A known
  Google email just logs in.
* **Guests** can still check out without an account. Checkout asks for the same details an account
  holds (name, phone, address with city and province, optional email, optional Facebook). Logged-in
  shoppers get all of it pre-filled and can edit it in My Account.
* **Perks**: saved address and details at checkout, order history, "Order again", wishlist,
  notifications bell.

Database change: `catalog/migrations/0016_customer_profile.py` (adds username, address fields and a
"welcome email sent" flag; existing shoppers are marked as already welcomed). Back up
`db.sqlite3` and run `python manage.py migrate`.
