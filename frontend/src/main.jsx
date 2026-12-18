// src/main.jsx
import './styles.css';
import React from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'; // <-- ДОБАВЛЕНО
import App from './App';

// Создаём клиент для React Query
const queryClient = new QueryClient(); // <-- ДОБАВЛЕНО

const rootElement = document.getElementById('root');
if (!rootElement) throw new Error('Failed to find the root element');

createRoot(rootElement).render(
  <BrowserRouter>
    <QueryClientProvider client={queryClient}> {/* <-- ОБЁРНУТО */}
      <App />
    </QueryClientProvider>
  </BrowserRouter>
);