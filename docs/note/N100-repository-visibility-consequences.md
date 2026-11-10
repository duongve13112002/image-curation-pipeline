# N100 Consequences of switching repository visibility, and forking control

- **Source:** https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/managing-repository-settings/setting-repository-visibility ; https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/managing-repository-settings/managing-the-forking-policy-for-your-repository
- **Class:** documented (read by the T-CI implementer through a summarizing fetch, quoted, 2026-11-11; not re-read by the PM)
- **Checked:** 2026-11-11
- **Used in:** tools/ci/README.md, decision 75 (CI visibility window)

## Private to public (each CI window)

- "The code will be visible to everyone who can visit GitHub.com"; "Your changes will be published as activity": the whole Git history can be read while public.
- "Anyone can fork your repository"; "GitHub will detach private forks and turn them into a standalone private repository".
- "Stars and watchers for this repository will be erased."
- "Actions history and logs will be visible to everyone."
- "All push rulesets will be disabled." The page does not say they come back after the return to private: check the rulesets after the first window (assumption: they need re-enabling by hand).
- "The repository will automatically gain access to GitHub Advanced Security features."

## Public to private (end of each window)

- "Current forks will remain public and will be detached from this repository": **a fork made during the window stays public**; the return to private does not undo it.
- "Stars and watchers for this repository will be erased, which will affect repository rankings."
- "Code scanning will become unavailable unless Code Security is enabled for this repository"; custom Dependabot alert rules are disabled unless Code Security is enabled; dependency graph and Dependabot alerts stay with read-only analysis.
- "Any published GitHub Pages site will be automatically unpublished" (GitHub Free).

## Forking control

- The forking policy setting is documented only for "a specific private repository owned by an organization", after an organization owner allows private forks. The page does not cover user-owned or public repositories. Finding: there is no documented way to stop forks of this user-owned repository while it is public.
