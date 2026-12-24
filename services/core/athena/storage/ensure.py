"""Deploy step: make sure the private Spaces bucket exists (run by scripts/migrate.sh)."""

from athena.storage.blobs import SpacesStore, get_store

if __name__ == "__main__":
    store = get_store()
    if isinstance(store, SpacesStore):
        created = store.ensure_bucket()
        print(f"storage: bucket {store.bucket} in {store.region} {'created' if created else 'exists'}")
    else:
        print("storage: no Spaces credentials; using the local folder")
