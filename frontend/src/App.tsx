import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link, NavLink, Route, Routes, useNavigate } from "react-router-dom";

import { api } from "./api";
import Auth from "./pages/Auth";
import CheckIn from "./pages/CheckIn";
import Checkout from "./pages/Checkout";
import EventPage from "./pages/EventPage";
import Gateway from "./pages/Gateway";
import Home from "./pages/Home";
import MyBookings from "./pages/MyBookings";
import { Dashboard, NewEvent, OrganiserHome } from "./pages/Organiser";
import { Empty, Private, useUser } from "./ui";

function Header() {
  const { user, loading } = useUser();
  const client = useQueryClient();
  const navigate = useNavigate();
  const logOut = useMutation({
    mutationFn: () => api("/auth/logout", "POST"),
    onSuccess: () => {
      client.clear();
      navigate("/");
    },
  });
  return (
    <header className="bar">
      <Link className="logo" to="/">
        Rowlock
      </Link>
      <nav aria-label="Main">
        <NavLink to="/" end>
          Events
        </NavLink>
        {user && <NavLink to="/bookings">My bookings</NavLink>}
        {user?.role === "organiser" && <NavLink to="/organiser">Organise</NavLink>}
        {user?.can_check_in && <NavLink to="/door">Door</NavLink>}
        {user ? (
          <button className="link" onClick={() => logOut.mutate()}>
            Log out
          </button>
        ) : (
          !loading && <NavLink to="/login">Log in</NavLink>
        )}
      </nav>
    </header>
  );
}

export default function App() {
  return (
    <>
      <Header />
      <main>
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/events/:id" element={<EventPage />} />
          <Route path="/login" element={<Auth mode="login" key="login" />} />
          <Route path="/register" element={<Auth mode="register" key="register" />} />
          <Route path="/bookings" element={<Private><MyBookings /></Private>} />
          <Route path="/checkout/:code" element={<Private><Checkout /></Private>} />
          <Route path="/pay/:ref" element={<Private><Gateway /></Private>} />
          <Route path="/organiser" element={<Private><OrganiserHome /></Private>} />
          <Route path="/organiser/new" element={<Private><NewEvent /></Private>} />
          <Route path="/organiser/:id" element={<Private><Dashboard /></Private>} />
          <Route path="/door" element={<Private><CheckIn /></Private>} />
          <Route
            path="*"
            element={<Empty to="/" action="See events">There is no page at this address.</Empty>}
          />
        </Routes>
      </main>
    </>
  );
}
