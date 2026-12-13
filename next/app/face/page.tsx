import Viewer from "./viewer";

export const metadata = {
  title: "3D portrait · Russel’s constellation",
  description: "Rotate and explore Russel’s 3D particle portrait.",
  robots: { index: false },
};

export default function Face() {
  return <Viewer />;
}
