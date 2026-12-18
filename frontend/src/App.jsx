import React from 'react';
import { Navigate, Route, Routes } from 'react-router-dom';

import Layout from './components/Layout';
import PrivateRoute from './routes/PrivateRoute';
import Problems from './pages/Problems';
import Dashboard from './pages/Dashboard';
import LoginPage from './pages/LoginPage';
import Admin from './pages/Admin';
import LawyerRegisterPage from './pages/LawyerRegisterPage';
import LawyerDashboard from './pages/LawyerDashboard';
import LawyerProfile from './pages/LawyerProfile';
import RegisterClientPage from './pages/RegisterClientPage';
import NotFound from './pages/NotFound';

function App() {
    return (
        <Routes>
            <Route element={<Layout />}>
                <Route path="/" element={<Problems />} />
                <Route path="/register" element={<RegisterClientPage />} />
                <Route path="/register-lawyer" element={<LawyerRegisterPage />} />
                <Route path="/lawyers/:id" element={<LawyerProfile />} />
                <Route path="/login" element={<LoginPage />} />

                <Route
                    path="/dashboard"
                    element={
                        <PrivateRoute roles={['client']}>
                            <Dashboard />
                        </PrivateRoute>
                    }
                />
                <Route
                    path="/lawyer-dashboard"
                    element={
                        <PrivateRoute roles={['lawyer']}>
                            <LawyerDashboard />
                        </PrivateRoute>
                    }
                />
                <Route
                    path="/admin"
                    element={
                        <PrivateRoute roles={['admin']}>
                            <Admin />
                        </PrivateRoute>
                    }
                />

                {/* Старые ссылки, которые могли сохраниться в закладках */}
                <Route path="/lawyer" element={<Navigate to="/lawyer-dashboard" replace />} />
                <Route path="/slots/:lawyerId" element={<Navigate to="/" replace />} />
                <Route path="/appointments" element={<Navigate to="/dashboard" replace />} />
                <Route path="*" element={<NotFound />} />
            </Route>
        </Routes>
    );
}

export default App;
