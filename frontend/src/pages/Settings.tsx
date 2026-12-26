import { useState } from "react";

import { PageTitle } from "../components/ui";
import { useAuth } from "../hooks/useAuth";

export function Settings() {
  const { user } = useAuth();
  const [quality, setQuality] = useState(localStorage.getItem("rd-quality") ?? "1080");
  return (
    <>
      <PageTitle title="Settings" />
      <div className="card max-w-lg space-y-4 text-sm">
        <p>
          Signed in as <strong>{user?.username}</strong> ({user?.email})
        </p>
        <label className="block">
          Default resolution
          <select
            className="field mt-1"
            value={quality}
            onChange={(e) => {
              setQuality(e.target.value);
              localStorage.setItem("rd-quality", e.target.value);
            }}
          >
            <option value="480">480p (slow networks)</option>
            <option value="720">720p</option>
            <option value="1080">1080p</option>
            <option value="2160">Native</option>
          </select>
        </label>
      </div>
    </>
  );
}
