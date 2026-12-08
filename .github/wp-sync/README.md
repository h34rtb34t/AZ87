# GitHub → WordPress sync

Every push to `main` that changes `index.html` mirrors the portfolio to
https://abdelatizelbane.wordpress.com. You keep editing `index.html` exactly as before.

## What it updates
- One WordPress page per project card (title, summary, the three case-study blocks, tags, demo video, PDF/GitHub buttons)
- The homepage (hero tagline, skills, About text, the project grid, contact)
- The "Projects by Discipline" page (Automation / Robotics / Mechatronics / Design lists, from `data-category`)

It never changes the GitHub site and never deletes anything on WordPress. If a page did not change, it is not rewritten.

## Adding a new project
Add a normal `.project-card` to `index.html`, with a new `data-project-id`, an image in the repo, and `data-category`.
On the next push the sync uploads the image, creates a page at `/<data-project-id>/`, and adds it to the grid.

## `wp_map.json`
Links each project id to its existing WordPress page (old 2013–14 addresses are kept), its featured image,
and WordPress-only extras (old photo galleries, old YouTube videos, extra PDFs). Edit only if you want to
change those extras.

## One-time setup (WordPress.com credentials)
1. WordPress.com → Me → Security → Two-Step Authentication: turn it on (needed for application passwords).
2. Same page → **Application Passwords**: create one named `GitHub sync`. Copy it.
3. https://developer.wordpress.com/apps/ → **Create New Application**
   (name `AZ87 sync`, website and redirect URL `https://h34rtb34t.github.io/AZ87/`, type **Web**). Copy the Client ID and Client Secret.
4. In this repo: Settings → Secrets and variables → Actions → **New repository secret**, add:
   - `WPCOM_CLIENT_ID`
   - `WPCOM_CLIENT_SECRET`
   - `WPCOM_USERNAME` = `abdelatizelbane`
   - `WPCOM_APP_PASSWORD` = the application password from step 2
5. Actions → **Sync to WordPress** → Run workflow (leave *Dry run* ticked) and read the log. Then run it again with *Dry run* unticked.

Until the secrets exist the workflow simply skips, so nothing can break.
To stop syncing, disable the workflow under Actions, or delete the secrets.
