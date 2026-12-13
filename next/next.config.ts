import type { NextConfig } from "next";

const config: NextConfig = {
  devIndicators: false,
  async headers() {
    return [
      {
        source: "/portrait-:hash.glb.br",
        headers: [
          { key: "Content-Type", value: "model/gltf-binary" },
          { key: "Content-Encoding", value: "br" },
          {
            key: "Cache-Control",
            value: "public, max-age=31536000, immutable",
          },
          { key: "Cross-Origin-Resource-Policy", value: "same-origin" },
          { key: "X-Robots-Tag", value: "noindex" },
        ],
      },
    ];
  },
};

export default config;
