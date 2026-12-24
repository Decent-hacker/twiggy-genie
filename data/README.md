# Twiggy Genie dataset

The [v1 archive](https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip) contains 120 restaurants across six cities, 3,000 dishes and 40 evaluation intents. The archive, raw files and generated SQLite database stay out of Git.

1. [Download](../scripts/download_dataset.py) checks the SHA-256 of the new or cached `data/source.zip` against `c05d33d4d9099778d618b759b38c6c995690047e83b50cb12ba56ad35ce5c68f` before extracting to `data/twiggy_genie_v1/`.
2. [Validation](../scripts/validate_dataset.py) checks IDs, 25 dishes per restaurant, city count, opening flags, diet and allergen fields, positive prices and prep times, and required intent fields.
3. [Seeding](../scripts/seed_database.py) runs validation and replaces the `restaurants` and `dishes` rows in `data/catalogue.sqlite`. It drops all restaurant descriptions because [8 of the 120 contain planted instructions](../docs/security.md#prompt-injection). The API reads the catalogue once at startup in read-only mode.

[Setup](../README.md#setup) runs both scripts. Restart the API after reseeding.
