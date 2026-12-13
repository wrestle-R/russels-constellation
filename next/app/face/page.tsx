import { notFound } from "next/navigation";
import Viewer from "./viewer";

export const metadata = {
  title: "3D portrait · Russel’s constellation",
  robots: { index: false },
};

export default function Face() {
  if (process.env.NODE_ENV !== "development") notFound();
  return <Viewer />;
}
