import Viewer from "../face/viewer";

export const metadata = {
  title: "Portrait studio · Russel’s constellation",
  robots: { index: false },
};

export default function PortraitStudio() {
  return <Viewer studio />;
}
