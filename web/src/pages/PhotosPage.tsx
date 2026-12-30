import { Page } from "../parts/Page";
import { text } from "../text/en";

export function PhotosPage() {
  return (
    <Page title={text.photos}>
      <p>{text.noPhotos}</p>
    </Page>
  );
}
