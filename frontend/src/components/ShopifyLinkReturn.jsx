// Susiejimo nuoroda iš Shopify: žetoną išsaugome ir po prisijungimo grąžiname vartotoją į Shopify puslapį.
import { useEffect } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../contexts/useAuth";
import { useCompanyProfiles } from "../contexts/useCompanyProfiles";

const KEY = "shopify_link_token";
const PATH = "/integracijos/shopify";
let pending = "";

export const getShopifyToken = () => {
  if (pending) return pending;
  try {
    return sessionStorage.getItem(KEY) || "";
  } catch {
    return "";
  }
};

export const setShopifyToken = (token) => {
  pending = token;
  try {
    if (token) sessionStorage.setItem(KEY, token);
    else sessionStorage.removeItem(KEY);
  } catch { /* lieka tik atmintyje */ }
};

// Vykdoma dar prieš React: žetonas dingsta iš adreso, kad nepatektų į analitiką
if (typeof window !== "undefined" && window.location.pathname.startsWith(PATH)) {
  const token = new URLSearchParams(window.location.search).get("token");
  if (token) {
    setShopifyToken(token);
    window.history.replaceState(window.history.state, "", window.location.pathname);
  }
}

export default function ShopifyLinkReturn() {
  const { isAuthenticated } = useAuth();
  const { profiles, initialized } = useCompanyProfiles();
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const ready = isAuthenticated && initialized && profiles.length > 0;

  useEffect(() => {
    if (ready && !pathname.startsWith(PATH) && getShopifyToken()) navigate(PATH, { replace: true });
  }, [ready, pathname, navigate]);

  return null;
}
