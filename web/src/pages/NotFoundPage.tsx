import { Link } from "react-router";
import { Page } from "../parts/Page";
import { text } from "../text/en";

export function NotFoundPage() {
  return (
    <Page title={text.notFoundTitle}>
      <p>{text.notFound}</p>
      <Link to="/">{text.toPhotos}</Link>
    </Page>
  );
}
