# Deploy on Vercel

ShelfFolio can run on Vercel alongside Render. Both hosts can deploy from the same GitHub repository.

## Set up a preview

1. Import the ShelfFolio GitHub repository into Vercel and select the Django preset. Keep the project root at the directory containing manage.py.
2. Set the environment variables in the Vercel dashboard. Use a separate PostgreSQL database or database branch and a separate S3-compatible bucket for previews.
3. Set SECRET_KEY to a new random value, DEBUG=False, SECURE_COOKIES=True and BEHIND_HTTPS_PROXY=True. Set DATABASE_URL and the S3 variables documented in .env.example. Set SITE_URL to the intended public origin and add any custom hosts to ALLOWED_HOSTS and CSRF_TRUSTED_ORIGINS.
4. Run python manage.py migrate --noinput against the preview database from a trusted environment with its connection string. Vercel collects static files automatically.
5. Test sign-in, product images, checkout and email on the preview. Configure the Google OAuth redirect URI and email settings for the preview if those features are enabled.

## Production

Keep Render running while testing. To share live orders and inventory across both hosts, configure the same production database and object storage on both, with consistent Django settings and secret keys where shared sessions are required. Use a single controlled migration process before deploying schema changes. Separate databases create separate stores.

Set SITE_URL and the allowed hosts and CSRF origins for the chosen production domain. Configure OAuth redirect URIs for that domain. Rate limits currently use Django's local cache, so configure a shared cache before relying on them across multiple instances. Check provider limits and costs before switching traffic.

Never commit .env files or database credentials. Vercel's deployment hostname is allowed automatically; custom domains still need configuration.
